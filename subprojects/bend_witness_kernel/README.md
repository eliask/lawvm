# bend_witness_kernel — experimental Bend 2 witness kernel (no production authority)

Machine-checked model of LawVM's witnessed-mutation kernel: immutable
labeled trees, raw-key spines, bind/write/diff/partition/blocking
residuals. EXPERIMENTAL — production `src/lawvm/` remains the semantic
authority; nothing here has production authority.

## Layout

- `kernel.bend`  — typed carriers (Tree/Step/Edit/Bind/WriteResult),
  resolution, write, observed diff, partition, replay, and the enforced
  input profile (`in_profile`, `apply_guarded` -> `Rejected` terminal).
- `seam.bend`    — transition-protocol model (apply_op adoption +
  derive_operation_outcome).
- `temporal.bend` — same-moment planning model (conflict detection and the
  withhold-unless-validated-precedence planner).
- `pit.bend`     — point-in-time selection model (owned-history selector
  status: NOT_YET / TRANSITION_SUCCESSOR / UNRESOLVED / EXCLUDED).
- `legal_state.bend` — address-closed legal-state value model (occupancy
  partition, profile/slot rule).
- `cut.bend`     — selected legal-state cut, per-locus selection (NOT_YET,
  frontier, withheld equal rank, retained base vs selected version).
- `rail.bend`    — temporary activation and cessation (two-rail
  overlay/background PIT selection).
- `lineage.bend` — migration lineage waves (the address an occupant holds
  after renumber/move events, with prefix rewriting) and provision_lineage.
- `bucket.bend` — n-ary same-moment buckets and `winner_op_id`.
- `frame.bend` — the two production occupant resolvers for one migration
  wave (exact-wave and prefix/specificity), and a proposed canonical
  resolver that refuses when the pre-act and post-act frame readings
  differ.
- `sorted_insert.bend` — sorted child insertion (the primitive behind
  insert_sorted and move).
- `shadow_check.py` — opt-in shadow checker: Bend kernels recheck the
  decisions production owners make during real replays (evidence only).
- `query.bend`   — selection model (derived label index vs traversal) and
  commitment strength (attrs-blind V0 projection vs full value).
- `LAWS.bend`    — the human-owned law statements (count: `grep -c '^law '`).
- `PROOF.bend`   — machine-checked proofs for every law.
- `sandbox.py`   — the only way the pinned binary is executed (podman).
- `checks.bend`  — executable witnesses (incl. norm-collision ambiguity,
  nested spine, positional-reorder coarseness, cone-domain dup cases,
  strict-ancestor emission, and conservative-vs-exact divergence).
- `kernel.bend` also defines `diff_positional`/`diff_pos` — the exact
  positional report (no duplicate-key collapse).  MODEL-SIDE: not
  independently proven to equal production/Python/legal actual change.
- `diff_harness.py` — differential checks vs production `tree_ops`,
  `mutation_boundary`, `apply_seam.apply_op`, `derive_operation_outcome`,
  `find`/`find_all`/`build_label_index`, `structural_subtree_hash` and
  `canonical_state_head`.

## Reproduction (Bend 2.0.39, pinned)

Toolchain provenance (official release, fully specified here — no
external doc needed):

  * Source : HigherOrderCO/Bend release 2.0.39 (bendlang/bend).
  * **Linux-x86_64 only.** The pinned sha256 below is for the
    Linux-x86_64 binary, so the named gate runs on Linux-x86_64 only.
    Other platforms CANNOT use this gate today: any other binary fails
    the sha256 check by design, and no foreign-hash bypass exists. A
    different platform pin would require a separately reviewed change
    to `PINNED_SHA256` — it is intentionally not user-overridable.
  * Archive sha256:
    `6cf462fd8f70b094a4950ebb709a9c4ffd8f1d1189d9cedf1fd63cd5d041c7ab`
  * Binary sha256 (`bin/bend`):
    `2ec160fa4486d33aff51e9eedcc294d6b531dc10c279c00b0c00685dae2045cd`
  * `bend version` must print `bend 2.0.39`.

**BENDTT prerequisite for `--verdict`**: `--verdict` is compiled through
the BENDTT backend, which requires **Lean 4.34.0** (or a prebuilt BENDTT
on PATH / `BENDTT`). Without it the verdict commands fail — the gate
surfaces bend's stderr so the missing dependency is visible, and still
exits nonzero (never a silent skip).

    bend kernel.bend --verdict     # -> ALL PROOFS CHECK (exit 0)
    bend PROOF.bend  --verdict     # -> ALL PROOFS CHECK (exit 0)
    bend checks.bend               # -> True{}
    uv run python diff_harness.py  # -> 42/42 checks passed (production side on host)

**Sandbox (owner rule)**: the downloaded binary is never executed on the
host. `sandbox.py` runs every `bend` invocation (including `bend version`)
as `podman run --rm --pull=never --network=none --memory=8g` with the
release dir, the optional BendTT kernel dir and this subproject mounted
read-only (default image `docker.io/library/python:3.12-slim`, override with
`BEND_SANDBOX_IMAGE`; it must already be local). The host only reads the
binary bytes for the sha256 pin. Release assets are fetched as plain bytes
(`curl -fL -o`), sha256-checked against the GitHub release API `digest`
and the pins here, and unpacked with `tar`; no installer runs. The BendTT
kernel for `--verdict` is built once INSIDE the sandbox from the archive's
`bend2/bendtt.lean` with the Lean 4.34.0 release tarball
(`lean-4.34.0-linux.tar.zst`, sha256
`caaa98356098c85dc0fcbbd28e1ec66f39eb6551829972b752ff20e1286b646b`) on PATH
and a dedicated scratch HOME, then passed as `BENDTT=<path>`.

`--verdict` rechecks every law through the Lean-proven BendTT kernel;
the checker fails closed (exit 1) on any unproved law — green cannot be
accidental.

## Named proof gate (opt-in)

    BEND_HOME=/path/to/bend-home python3 proof_gate.py   # or BEND=/path/to/bend

Runs all four checks above and fails closed:

  * missing `bend` -> exit 2 (unverified, reported — never skipped);
  * binary sha256 != pinned, or `bend version` != `bend 2.0.39` -> exit 2
    (`/bin/true` and arbitrary substitutes are rejected before checks run);
  * any check's exit code or required output (`ALL PROOFS CHECK`, exact
    `True{}`, `42/42 checks passed`) deviates -> exit 1, with command stderr printed.

**CI opt-in limitation (explicit)**: this gate is NOT invoked by
`--affected` subproject routing and is NOT part of any default gate. The
isolated `pyproject.toml` makes the subproject *recognized* by routing;
recognition does not run Bend. No CI job currently exercises the proofs —
running the gate is a deliberate local step requiring the pinned
Linux-x86_64 binary plus Lean 4.34.0/BENDTT. That is a real limitation,
not a claim that CI verifies the kernel.

Hermetic routing/negative tests (no Bend needed):
`uv run --project . pytest tests`

## Assumptions and limits (declared, machine-visible)

- **Numeric encoding**: Step/Attr/text are Nat codes, not strings.
  `norm(n)=n-9*floor(n/10)` models ASCII `_norm` collisions (code 12 ~ "2."
  -> 2). This is a proof-oriented representation, not production identity.
- **Exact label plane (harness)**: the production differentials encode each
  raw label through a per-run codebook. Each production
  `normalized_label_key` class gets an index k (at most 19 classes), and
  each distinct raw label in that class gets a distinct code c < 100 with
  `norm(c) = k`. Within one run, equal raw codes mean equal raw labels, and
  equal model norms mean equal production `_norm`. A run that exceeds this
  capacity fails loud. The older numeric encoding (`"2."` -> 20) survives
  only in the `Lbl`-plane check, which characterizes that encoding.
- **Rejected-input profile (enforced)**: label codes >=100 stand for
  inputs whose production `_norm` is Unicode-aware (`\w` keeps ä/ö);
  `apply_guarded` returns `Rejected` instead of silently modeling them.
- **Confinement, two strengths**: `confined_{replace,remove,insert}`
  prove every emitted path EXTENDS the boundary under `wf` + `unique_walk`
  + `nodup_spine` (no raw-duplicate sibling keys on spine levels).  The
  `confined_*_cone` laws drop `nodup_spine` entirely: under `wf` +
  `unique_walk` alone every emitted path is COMPARABLE to the boundary
  (`is_prefix(q,B) || is_prefix(B,q)`) — duplicate-key levels collapse to
  level-base ancestors or descend past unchanged dup-groups, never a
  lateral escape.  `checks.bend` w7 witnesses the cone-only domain
  (raw-dup siblings off the spine step: `unique_walk` holds,
  `nodup_spine` fails, production writes the same case cleanly —
  `dup_offstep` differential case).
- **Off-spine duplicates**: duplicate detection in the model diff is by
  RAW key; normalized collisions are handled by the separate `collide`
  ambiguity layer (production `norm_collide` case).
- **Ancestor emissions are real, not safe**: `checks.bend` w9 shows a
  hand-built pair (a changed deep duplicate group — unreachable via
  `ws` + `unique_walk`, since a ws write cannot touch a dup group) whose
  diff emits a STRICT ancestor `[L1]` of the deeper boundary; production
  `diff_ir_paths` emits the same ancestor (`dup_deep_ancestor` case).
  This is why the cone laws' conclusion is a disjunction — it is NOT a
  claim that ancestor coverage is a safe mutation nor a proof of the
  LawVM mutation boundary.
- **eId-stable reorder**: the model diff is positional; on hand-built
  reorders it is coarser than production's stable-eId pairing (blocking
  over-approximation). `ws`-produced trees never reorder, so the proved
  theorems are unaffected; `checks.bend` shows the coarse case honestly.
- **No Python equivalence theorem**: correspondence is by construction +
  differential witnesses only. `partition_total`/`replay_total` prove
  totality of the account, not bucket correctness (named as such).

## Content-sensitive partition conservation (delta)

Two laws tighten the count-only `partition_total` into exact accounting,
mirroring `mutation_boundary.partition_changed_paths` (model-side only):

- `partition_member_total` — `mem(q, ps) == (mem(q, cov) || mem(q, un))`:
  every input path lands in covered-or-unexplained exactly (no loss, no
  spurious output).
- `partition_disjoint` — `mem(q, cov) && mem(q, un) == False{}`: no input
  is double-counted across the two buckets.
- `partition_count_total` — `count_path(q, ps) == count_path(q, cov) +
  count_path(q, un)`: exact per-element occurrence accounting — the
  membership/disjoint pair alone does NOT capture multiplicity
  ([A,A,B] -> [A]/[B,B] satisfies both); the count law is the true
  multiplicity statement.

Bucket ORDERING is intentionally not claimed: no order law is proved.
Executable witness w14 asserts concrete occurrence counts; production
`partition_account` asserts per-element counts too (12/12).

Both are premise-free (total over `ps`, `al`, `q`); executable witnesses
w13 (duplicate/omitted/misclassified/reordered inputs) and the production
`partition_account` differential (12/12) corroborate the shape only — no
Python or legal equivalence is claimed. All previously landed laws are preserved.

## Content-sensitive transition/history (delta)

Two laws turn `replay` from a count-only relation into exact content:

- `replay_results_content` — `rout.results(replay(t, ops)) ==
  apply_seq(ops, t)`: the emitted result list IS the independent
  sequential-application history (each `apply_edit` outcome threaded
  through `wres.next_tree`), not merely the right length.  This is the
  accumulator-reversal correctness of `replay.go`.
- `replay_tree_content` — `rout.tree(replay(t, ops)) == rfinal(ops, t)`:
  the final tree is sequential application.

Model-side only: `apply_seq`/`rfinal` are model formulations; no direct
production replay consumer is bridged, so no Python equivalence is
claimed.  Executable witness w15 (Written-then-Missing 2-op history)
checks tags, length, and final-tree equality via empty positional diff.

## Real ordered-replay differential bridge (delta)

`diff_harness.py` generates a `.bend` file per case and executes the
PINNED Bend binary on the same encoded inputs that the Python harness
receives.  The Python side is a sequential harness over production
`tree_ops` primitives — it is NOT a production replay entry point and its
composite behavior is not generalized to legal replay.  Output counts are
separated: 17 agreement checks, 1 disclosed divergence, 1 adversarial
negative control (19 total).

- Production receivers are real `tree_ops` primitives: `resolve`
  (missing), `replace_at`/`remove_at`/`insert_after` (Written),
  `insert_after` `ValueError` (Ambiguous).  Sequential threading mirrors
  the model's `replay`.
- Bend side runs `replay` on identically encoded `ROp` lists; emitted
  result tags AND the complete final tree (via empty `diff_positional`
  against the encoded production tree) must match.
- `bridge_success` / `bridge_missing` / `bridge_dependent`: agreement.
- `bridge_divergence_ambiguous`: DISCLOSED divergence — the model's bind
  refuses a normalized sibling collision (`"2"` vs `"2."`) with
  `Ambiguous` while production `replace_at` silently writes the first
  match.  Asserted as divergence, not agreement.
- `bridge_adversarial`: a deliberately wrong expected tag yields
  `False{}` — the comparison is non-vacuous.

Model agreement is not legal correctness; the divergence case documents a
real semantic difference.  Model-side only.

## Encoding boundary — the `Lbl` plane (proved, model-side)

`kernel.bend` now carries a first-class source-label type `Lbl`
(`D1{d}` one digit, `D2{t,o}` two digits incl. leading zeros, `DT{d}`
dotted `"d."`) with `enc : Lbl -> Nat`, `lbl_ok : Lbl -> Bool`, and
`nl : Lbl -> Nat` (the model digit-sum normalization).  Three laws tie
the named relations to equality, all proved in `PROOF.bend`:

- `enc_class_exact`: `Nat.is_eq(enc a, enc b) == enc_class_eq(a,b)` —
  the encoding's *exact* conflation classes: leading zeros (`"05" ~ "5"`),
  trailing-zero-vs-dot (`"20" ~ "2."`, `"0" ~ "0."`).  Production `_norm`
  distinguishes all of these — the model is provably encoding-blind there.
- `norm_code_exact`: `nl(l) == norm(enc(l))` — `norm(10a+b) = a+b`
  (digit-sum), proved via `Nat.divmod` phase lemmas.
- `norm_code_class`: `Nat.is_eq(norm(enc a), norm(enc b)) == norm_class_eq(a,b)`
  — strictly coarser than `_norm` (`"23" ~ "5"` in the model; production
  keeps them distinct).

The harness' `lbl_plane_exhaustive` check evaluates both relations
pointwise on all 120x120 = 14400 admitted label pairs (batched — a single
14400-deep `chk2` recursion overflows Bend's machine stack) against the
Python-side `_lcode`/`_dsum` characterizations and reports, measured not
asserted: the model norm-class is coarser than production `_norm` on
790 pairs, and the encoding is blind to `_norm`-distinct labels on
40 pairs.  These are model theorems about the declared encoding only;
no Python or legal equivalence is claimed.  `lab` now emits only labels
inside this domain (the earlier `"s"+n` stand-in could not round-trip
through the numeric encoding and was dead domain).  The digit-sum coarseness
above is a property of the numeric `Lbl` plane only; the production
differentials use the exact label plane (see Assumptions), which has no
`"23" ~ "5"` conflation.

Harness encoding: node text and string attributes are encoded through a
per-run codebook (equal code <=> equal string), so tree comparisons see
text and attribute changes; unknown kinds fail loud instead of sharing
code 0.

## Mutation boundary at the receipt (proved; production-differential)

AGENTS §1.0 (`changed_paths ⊆ target_region(op)`) composed from the
confinement laws and the partition: under `wf` + `unique_walk` +
`nodup_spine`, the observed diff of a witnessed write has NO unexplained
path against the kernel's `allowed_prefixes`, which mirror
`mutation_boundary.operation_storage_boundary_prefixes`:

| law | edit | allowed prefix |
| --- | --- | --- |
| `boundary_remove_explained` | Remove (production REPEAL / remove_at) | parent of the target |
| `boundary_insert_explained` | InsertAfter (production INSERT) | the container |
| `boundary_replace_rekey_explained` | key-changing Replace | parent of the target |
| `boundary_replace_same_key_explained` (via `confined_replace_same_key`) | same-key Replace | the target itself |

`confined_replace_same_key` sharpens `confined_replace` when the payload
keeps the target's raw key: every emitted path extends the target path,
because the parent's child-key sequence is unchanged and the parent never
emits.

RENUMBER / MOVE (AGENTS §1.6) have NO law: the model has no sorted-insert
write.  `move_accounting_differential` covers them by model accounting on
production outputs: `tree_ops.move_at_witnessed` moves a section across
chapters (MOVE) or relabels it in place (RENUMBER), with the real
`LegalOperation` prefixes [source parent, destination parent].  On every
receipt (76; 4 production guard refusals n/a) the model's diff+partition of
the production pair agrees with the production report; the landed node is
the source node relabelled (content conserved under the raw lookup) and the
source is vacated; MOVE rows declaring the wrong destination chapter are
flagged by both (32/32).  The PIT-side rule that a RENUMBER vacancy needs a
unique matching migration event (`timeline_materialization`) is not
modeled.

`boundary_receipt_differential`: production `tree_ops` writes and
`build_operation_mutation_boundary_report` with the real
`LegalOperation`-derived prefixes, over sibling-label pairs from
`1,2,3,5,23,2.` plus nested and two-host trees, x {same-key replace,
rekey replace, repeal, insert}.  On every applicable row (449; 853
unresolved/refused rows are counted as n/a, any other production exception
fails) the model's diff+partition on the PRODUCTION before/after pair
agrees with production on "unexplained is empty".  The 6 adverse rows
(write under host 1, declared under host 4) are flagged by both.  On 338
of the 347 rows where the law premises hold (including the replace key
premise, evaluated per row), the model's own write equals the production
write, so the proved conclusion transfers to that production write (80
same-key replace, 80 rekey replace, 80 repeal, 98 insert).  On every write
row the model's `allowed_prefixes` equals production
`operation_storage_boundary_prefixes` for the real `LegalOperation`
(443/443), so the law's boundary is production's, not a transcription.  The 9 premise-holding rows where the writes differ are
measured and printed. All 9 come from one production behaviour:
unwitnessed production primitives resolve a raw `"2"`/`"2."` step to the
first normalized match among the siblings `"2"` and `"2."`. They write a
node whose raw label differs from the declared step, which is the known
collision class that the witnessed `*_witnessed` primitives reject. The
`"5"`/`"23"` insert-anchor gap that the numeric encoding produced (model
coarseness) is gone under the exact label plane.

## Transition protocol — `seam.bend` (proved; production-differential)

`seam.bend` models the adoption decision of core `apply_seam.apply_op` and
the outcome projection `operation_calculus.derive_operation_outcome` over
the kernel trees: bind against the immediate prestate, execute in
isolation (the candidate), check the actual footprint (`kernel.diff` +
`kernel.partition` against the declared prefixes), adopt the state and its
outcome together or keep the prestate.  All laws are proved in
`PROOF.bend` (`--verdict` clean):

| law | statement | production link |
| --- | --- | --- |
| `derive_applied_requires_landed` | APPLIED only from a landed write | 384-row exhaustive differential |
| `derive_noop_requires_declaration` | DECLARED_NOOP needs an explicit no-op record; an unresolved no-write never reads as zero-output | same |
| `seam_failed_keeps_base` | a failed candidate never becomes current | 72 real `apply_op` attempts |
| `seam_unlanded_keeps_base`, `seam_landed_is_candidate` | the next state is exactly the prestate or exactly the checked candidate | same |
| `seam_state_ledger_agree` | the outcome is APPLIED iff the state advanced | same |
| `seam_outcome_total` | the seam never hands the outcome carrier a refused combination | same |
| `seam_block_footprint` | in `block` mode the adopted state's diff has no unexplained path | same |
| `seam_stale_not_adopted` | MODEL-ONLY: a candidate bound to a stale prestate never lands | `seam_stale_differential`: production binds the prestate only by the materializer contract; with a contract-violating materializer it adopts a lost-update candidate in `off`/`observe` (block rejects it), exactly as the unbound `seam.seam` predicts |

Differentials:

- `seam_derive_exhaustive`: production `derive_operation_outcome` over its
  whole declared input domain (lw, cw, mca, fcw, codes-nonempty, recovery
  disposition, no-op declaration, identity residuals present/absent = 384
  rows) vs `seam.derive_disp`/`derive_sub`.  The 5 rows the production
  carrier refuses (rejected with no typed residual -> ValueError) are the
  model's `Invalid`.  Every row must be compared; an unexpected production
  exception fails the check.  `seam_derive_adversarial` is its negative
  control.  The residual-free op uses a synthetic artifact whose anchor
  hash is the real sha256 of its declared bytes.
- `seam_apply_op_differential`: real `apply_op` with a synthetic
  materializer, boundary_mode (off/observe/block) x candidate (in-region /
  out-of-region / unchanged) x claim x failure (recover=skip) x no-op
  declaration = 72 attempts.  Adopted state (complete tree), landed flag
  and disposition must equal `seam.seam` on the same encoded inputs; each
  production attempt is also checked directly against the protocol
  (landed <=> APPLIED, unlanded keeps the exact prestate object, failed
  never adopted).

Declared limits: occupancy, phase-local admission, footprint_mode, closure
block, receipt-totality rollback and the rewrite/raise recovery branches
are not modeled; the differential stays in their non-blocking defaults.
`derive_operation_outcome` on its own maps `landed_write=True,
failed_candidate_write=True` with no codes to APPLIED/LANDED; only the
caller (`apply_op` adds `failed_materializer_mutation`) keeps that
combination unreachable.  The model proves the seam-level property, not a
stronger classifier contract.  In `off`/`observe` mode an out-of-region
candidate IS adopted (2 of the 5 APPLIED rows): "check the actual
footprint" binds only in `block`.

## Selection and commitment strength — `query.bend` (proved; production-differential)

| law | statement | production link |
| --- | --- | --- |
| `index_lookup_agrees` | for every tree, base path and normalized key, the unscoped answer read through a rebuilt label index equals the traversal answer (order and multiplicity) | `query_index_differential`, 512 unscoped rows |
| `scoped_index_agrees` | the index's scoped answer (targets whose raw path has a scope entry as a strict raw prefix) equals the semantic scoped traversal `trav_sc` (targets with a strict ancestor carrying the scope's normalized key), order and multiplicity | `query_index_differential`, 768 scoped rows |
| `full_root_refines_v0` | full-value identity (`node_eq`) implies attrs-blind identity (the V0 projection) | `commitment_strength_differential` |
| `v0_conflates_restrict_start_date` | witness: two sections differing only in a RestrictStartDate-style attribute are V0-equal and full-value-distinct | same: production `structural_subtree_hash` equal, `canonical_state_head` distinct |

Differentials:

- `query_index_differential`: 128 trees (two chapters from labels
  `1,2,2.,3`, with and without a top-level section) x 4 unscoped and 6
  scoped queries.  Unscoped: model `look(idx)` must equal production
  `find_all(..., label_index=build_label_index(t))` AND model `trav` must
  equal production `find_all` without an index (512/512).  Scoped: model
  `look_scoped` (the production index branch) and the semantic `trav_sc`
  both equal the production indexed answer (768/768), and the production
  no-index scoped answer is counted against `trav_sc` (708/768 at
  0e9261a3f; it becomes 768/768 when the scoped traversal is fixed).  The label set is
  checked first: model norm-equality == production `_norm` equality on it.
  `query_index_adversarial` is its negative control.
- `query_index_traversal_divergence` (DISCLOSED production divergence,
  reported in `.tmp/reports/bend_findings_2026-11-06.md`, not fixed here):
  the production scoped traversal disagrees with the production index on
  60/768 enumerated rows (40 duplicate raw scope labels, 20 normalized
  scope collisions `"2"`/`"2."`, including a phantom path whose raw scope
  step names a node it was not found in).  A third, unscoped class lies
  outside the model's label plane: the index skips unlabeled nodes while
  the traversal matches them to an empty-normalized query (`"."`).  Each
  class prints `diverges` (bug present) or `fixed` (no-index answer equals
  the index answer); any other production answer fails the check.

Declared limits: unlabeled nodes are outside the Nat label plane; only
core `tree_ops.find`/`find_all` are compared — FI `ReplayState.find`
always passes an index and was not compared separately.  Commitment
strength is about the model's attrs-erasing projection and `node_eq`; the
SHA-256 recipes themselves are not modeled (no collision-freedom claim).

## Same-moment planning — `temporal.bend` (proved; production-differential)

AGENTS §1.7 and the "partial order until an order is justified" rule.  The
model mirrors `cross_act_same_moment._default_payloads_incompatible`, the
shared `(effective date, target)` bucketing with distinct non-empty acts,
and `op_ordering._admit_same_moment_conflicts`.

| law | statement |
| --- | --- |
| `conflict_symmetric` | conflict detection does not depend on argument order |
| `same_act_never_conflicts` | two ops of one affecting act never conflict |
| `plan_order_independent` | the planner's outcome for a same-moment pair (withheld / named winner last / independent) is the same for both input orders and every winner choice |
| `conflict_withheld_without_precedence` | a conflict with no validated winner is withheld, never resolved by list order |
| `precedence_winner_last` | a validated winner naming a participant's act makes that participant the final write |
| `precedence_nonparticipant_withheld` | a "winner" that is neither participant's act authorizes nothing; the conflict stays withheld |

`same_moment_differential`: 81 ops (date {"", d1, d2} x target {(), s1, s2}
x act {"", A, B} x {REPEAL, REPLACE, INSERT}), all 6561 ordered pairs.
Production `detected_same_moment_conflicts_from_ops` equals `tm.conflict`
and production `order_ops` with no precedence claims (both accepted / both
withheld) equals `tm.plan2(.., 0n)` on every pair (24 conflicts, all
withheld).

`precedence_winner_differential` covers the winner branch. It runs the same
6561 pairs, each with one real `SameMomentPrecedenceClaim` naming winner act
A, B or C, where C is never a participant. The claim carries the pair's
date, target and two acts, plus a recognized basis, and production
validation decides whether it binds. Another 24 rows give each conflict two
validated claims naming different winners. That gives 19707 rows. On every
row, production `order_ops` with the claims equals `tm.plan2`:
- both withheld;
- independent (both accepted, `temporal_sequence_stable`);
- the winner placed last under `validated_same_moment_precedence`.

Each conflict yields 2 winner-last rows and 1 withheld row (from C). The
disagreeing pairs are all withheld; the model states them as no validated
winner (`w = 0n`), not as a model of claim composition.

Declared limits:
- `temporal.bend` handles pairs only. n-ary buckets and `winner_op_id`
  are in `bucket.bend` (next section);
- effective-time sorting across instants is not modeled. Temporary
  activation and cessation are in `rail.bend`.

## n-ary same-moment buckets and `winner_op_id` — `bucket.bend` (proved; production-differential)

`bucket.bend` extends `temporal.bend` from pairs to one (effective date,
target) bucket of any size. The rules it models:
- an op is a participant when it conflicts (`tm.conflict`) with some op of
  the bucket;
- a claim (winner act w, winner op wo) binds when w is a participant act
  and wo is absent (`0n`) or the id of exactly one participant, which
  belongs to act w;
- without a binding claim, every participant is withheld and the other ops
  keep their order;
- with a binding claim, the participants are reordered inside their own
  slots: losers, then winners, with wo last among the winners.

| law | statement |
| --- | --- |
| `bucket_reorder_conserves` | for every op id, the reordered participants contain it as often as the participants do: the reorder never drops or duplicates an op |
| `bucket_winner_op_last` | a bound `winner_op_id` is the final write of the conflict |
| `bucket_unbound_withholds` | without a binding claim, the plan is exactly the non-participants, in order |
| `bucket_bound_keeps_others` | with a binding claim, every non-participant slot keeps its own op, in order |

Production differential (`bucket_winner_op_differential`). Ops share one
effective date and one target, drawn from affecting act {"", A, B} x
{REPEAL, REPLACE, INSERT} (9 ops). Buckets are all lists of length 0..4
(7381). Each bucket runs with no claim, and with one real
`SameMomentPrecedenceClaim` per winner act {A, B, C} (C is never a
participant) x `winner_op_id` {absent, each op of the bucket}. That gives
115330 rows:
- 82354 with no conflict, in order;
- 23670 with the conflict withheld;
- 5742 reordered;
- 3564 bound with the order unchanged.

The claim carries the detected conflicting acts, the date, the target and
a recognized basis, and production validation decides whether it binds. On
every row, the accepted op ids, in order, from production `order_ops` equal
`bk.plan`.

### Several buckets, several claims, duplicate and missing op ids — `bk.mplan`

`bk.mplan` composes the same per-bucket reorder over a whole op list:
- an op whose id is missing (`0n`) or held by another op of the list is
  withheld (`bk.uniq`), and so is every participant of a bucket that has
  such a participant (`bk.all_uniq` over `bk.kparts`): no claim binds that
  bucket;
- every (date, target) bucket is resolved on its own;
- a claim binds its bucket when its act set equals the bucket's
  participant acts and `bk.binds` holds;
- a bucket is resolved when its binding claims name exactly one distinct
  (winner act, winner op);
- resolved buckets reorder their own participants in their own slots, and
  unresolved buckets withhold theirs.

Output entries are op codes (id * 100 + act * 10 + kind), so ops that share
an op id stay distinguishable.

| law | statement |
| --- | --- |
| `duplicate_winner_op_never_binds` | a winner_op_id that is not unique among the participants never binds |
| `claim_for_other_bucket_ignored` | a claim for another (date, target) does not touch a bucket's resolution |
| `claim_order_independent` | swapping two adjacent claims, at any position, gives the same resolution: claim list order never chooses a winner |
| `disagreement_stays_unresolved` | once two binding claims disagree, no further claim resolves the bucket |
| `ambiguous_identity_slot_withheld` | an op whose id is missing or shared adds no accepted entry |
| `ambiguous_bucket_participant_withheld` | a participant of a bucket that holds an op with a missing or shared id adds no accepted entry |

Production differential (`bucket_multi_differential`), against
`order_ops` with real claims. 72514 rows in two parts.

Part 1, several buckets and claims:
- ops are drawn from target section 1/2 x act {A, B} x
  {REPEAL, REPLACE, INSERT}, in every list of length 0..3, with unique ids;
- claim sets: none; every single claim (target x winner {A, B} x
  winner_op_id {absent, each op}, plus one claim per target with the act
  set {A, C}); and every pair of the winner_op_id-free claims (agreeing,
  disagreeing and cross-bucket pairs).

Part 2, duplicate and missing op ids: lists of length 2..3 whose op-id
patterns repeat an id or leave it empty, with claims naming each non-empty
id.

Rows by class:
- part 1: 52582 in order, 8340 withheld, 2484 reordered;
- part 2: 3216 with every op withheld, 5892 with some op kept (a
  unique-id op outside the ambiguous op's bucket); none reordered.

On every row, the accepted ops in order equal `bk.mplan`.

O12 (findings report) is closed in production: `order_ops` withholds
every occurrence with a missing or duplicated op id, and every participant
of a same-moment conflict that contains one, under
`APPLY.OPERATION_IDENTITY_AMBIGUOUS`. Before the fix such a conflict was
reordered under a claim (524 part-2 rows), and the only trace was
`operation_identity_status = "missing_or_duplicate_op_ids"`.

Not modeled:
- claim schema errors (non-ISO date, empty target, fewer than two acts);
- buckets on several dates in one list (the differential uses one date;
  the model keys on (date, target));
- `bk.plan` (one bucket) is not proved equal to `bk.mplan` on a
  one-bucket list. The differential covers both.

## Point-in-time selection — `pit.bend` (proved; MODEL-ONLY)

Transcribes the decision core of the FI owned-history point-in-time selector
(`finland/effective_time_programme_consumption.py`, `OwnedHistorySelectionStatus`).

| law | statement |
| --- | --- |
| `successor_on_instant` | a committed transition is TRANSITION_SUCCESSOR on its own instant |
| `not_yet_before_instant` | strictly before the instant it is NOT_YET |
| `successor_persists` | for every fact kind, once a successor at `a`, a successor at every `b >= a` |
| `unresolved_never_successor` | an unresolved required effect is never a successor |
| `unknown_activation_never_not_yet` | an unknown activation never fabricates NOT_YET |
| `select_order_independent` | the selected cut between two owned facts does not depend on their order; equal source orders are ambiguous |

MODEL-ONLY: no production differential — the selector's input carriers
(consumed programme history, typed terminals with roots) are not built by
the harness.  The correspondence is a transcription of the decision code.

## Address-closed legal-state value — `legal_state.bend` (proved; production-differential for positive occupancy)

Models the contract in `notes/LAWVM_LEGAL_STATE_VALUE_PROGRAM.md` §2/§6
(declared loci = positively occupied disjoint-union explicitly negative):

| law | statement |
| --- | --- |
| `produced_locus_partitioned` | in a produced state every declared locus has exactly one entry and it is decided (positive or explicit negative) |
| `missing_locus_not_produced` | a declared locus with no entry blocks production (a missing positive entry is never an invented negative) |
| `unresolved_locus_not_produced` | an unresolved / unavailable / contradicted locus blocks production |
| `stray_entry_not_produced` | an entry outside the declared universe blocks production |
| `fragment_cannot_fill_full_slot` | a fragment profile never fills a complete-statute slot |
| `fragment_fills_only_its_domain` | a fragment slot accepts only a fragment of exactly its domain |

Production differential (`occupancy_partition_differential`) against
`lawvm.core.address_closed_legal_state`. The run is exhaustive over the
declared universes {a}, {a,b} and {a,b,c} of flat body loci, times every
candidate locus sequence of length 0..4 over {a,b,c,d}, where d lies
outside every universe. That gives 1023 rows. Candidate loci are exact
copies of the declared loci, so only population defects can fire. On every
row:
- model `ls.produced` equals production `check_address_closed_profile`
  returning `AddressClosedProfileCheckProduced`;
- the model facets missing / stray / duplicate equal the production
  refusal facets `ABSENT_LOCUS` / `OUTSIDE_LOCUS` / `REPEATED_LOCUS`;
- a produced state's locus population is exactly the declared one.

All seven nonempty refusal-facet combinations occur, and 9 rows are produced. V1 has positive
occupancy only (`NegativeOccupancyOutsideProfile`), so every model entry is
`Pos`. `unresolved_locus_not_produced` and the explicit-negative half of
`produced_locus_partitioned` have no production counterpart and stay
model-only.

`fragment_slot_differential` compares `ls.fills` with the slot premise of
`lawvm.core.selected_legal_state_cut`. A value fills a request slot iff
`selected_legal_state_premise_prerequisites` reports no
`BASE_SCOPE_MISMATCH`. The values compared are a closed full-work value and
a closed body fragment, against the `FULL_WORK` and `BODY_FRAGMENT` slots;
all 4 agree. The same fragment-shaped forest closed as `FULL_WORK` is
refused. V1 has one fragment domain (the body), so the model domain is `0n`
on both sides, and the cross-domain half of
`fragment_fills_only_its_domain` is model-only.

Not modeled: topology closure (parent, legal sibling order, content,
occurrence references, documentary compartments, the attr profile).

## Selected legal-state cut — `cut.bend` (proved; production-differential)

`cut.bend` transcribes the first-profile per-locus selection of
`lawvm.core.selected_legal_state_cut`, both `_select_locus` and its
independent restatement `_check_locus`. A candidate is `Cand{eff, ok, base}`,
where `ok` means "no unavailable fact" and `base` means "base role". The
model computes the locus outcome (`cut.out`) and every candidate's
disposition (`cut.at`).

| law | statement |
| --- | --- |
| `cut_inactive_before_instant` | a candidate effective after the query instant is `INACTIVE_BEFORE_QUERY` (NOT_YET) |
| `cut_at_most_one_selected` | a locus has at most one `ELIGIBLE_SELECTED` candidate at any instant |
| `cut_equal_rank_selects_none` | a frontier of two or more equal-rank candidates selects none (withheld, never resolved by position) |
| `cut_base_retained_before_instant` | a base state with one later complete snapshot is retained at every instant strictly before the snapshot instant |
| `cut_successor_on_instant` | that snapshot is the selected version ON its instant |

`cut_at_most_one_selected` and `cut_equal_rank_selects_none` follow from one
counting lemma: the number of selected candidates equals the frontier size
when the frontier has exactly one member, and is 0 otherwise.
`--check-only` and `--verdict` both pass. A probe that restates
`cut_successor_on_instant` with a retained outcome is rejected.

Production differential (`selected_cut_differential`): exhaustive over
candidate lists of length 0..3, drawn from effective dates {2001, 2002, 2003}
x {base role, complete snapshot, temporary snapshot}, x query instants
{2000..2004}. That gives 4100 rows. On every row, production
`_select_locus` equals `_check_locus`, and model `cut.out` / `cut.at` equal
the production locus outcome and every candidate disposition. All four
outcomes occur (unavailable 2898, retained 391, selected 391, withheld 420).

The differential drives the owner's private per-locus relation, which is the
same seam its own tests use. The public `compute_selected_legal_state` needs
a `VerifiedTimelineCompilation`, which the harness does not build. The
crosswalk, facet loci, base-content mismatch, snapshot relations and
assembly are outside the model.

This is the core selected-cut relation. `pit.bend` transcribes a different
owner (the Finland owned-history selector) and stays model-only.

## Temporary activation and cessation — `rail.bend` (proved; production-differential)

`rail.bend` transcribes the two-rail active-frontier decision of
`lawvm.core.timeline_selection.select_active_version_ex`:
- a version is eligible at day q when it is effective on or before q and
  has no expiry, or its exclusive expiry is after q;
- the overlay is the latest eligible temporary version, and the background
  is the latest eligible permanent version;
- the overlay governs unless the background supersedes it. That happens
  when the background version is later and comes from an independent
  source, or takes effect on or after the overlay's last in-force day;
- otherwise the background governs, and with neither the address is absent.

| law | statement |
| --- | --- |
| `temporary_not_yet_before_activation` | before its activation day a temporary version is not in force; the base state governs |
| `temporary_governs_in_window` | inside its window `[e, x)` the temporary version governs over the base state |
| `cessation_is_background_selection` | once every temporary version has expired, the selection is exactly the background (permanent-only) selection at that day |

`cessation_is_background_selection` is the "cessation, not undo" rule. When
a temporary assignment ends, it is closed. The successor is the background
frontier at that day, and that frontier keeps every permanent change made
during the window. The pre-start statute is never restored wholesale. A
probe that restates each law with a wrong outcome is rejected.

Production differential (`temporary_rail_differential`). Each timeline has
three parts:
- a base permanent version (day 0, no source);
- one temporary version `[e, x)` from act T, with 1 <= e < x <= 5;
- optionally, a later permanent version at day 1..5, from act T (the same
  source) or act P (an independent source).

There are 10 x 11 such timelines, queried on days 0..6, for 770 rows. On
every row, model `rl.sel` equals production `select_active_version_ex`:
either absent, or the same selected version. The selections are base 250,
temporary 199 and later permanent 321. A mutation probe that disables the
supersede rule fails the differential.

Not modeled, and outside the differential domain:
- equal effective dates within one rail (the model withholds; production
  ranks by source and operation sequence);
- territory and applicability;
- in-force enactment dates;
- repeal placeholders and the detached expiry horizon;
- overlay conflicts.

## Sorted insertion — `sorted_insert.bend` (proved; production-differential)

`sorted_insert.bend` transcribes `tree_ops._insert_child_sorted`, the
child-list primitive behind `insert_sorted` and `move_at_witnessed`. The new
child goes immediately before the first sibling of the same kind whose sort
key is strictly greater than its own; with no such sibling it is appended.

| law | statement |
| --- | --- |
| `ins_length` | insertion adds exactly one child |
| `ins_conserves_siblings` | removing the inserted child gives back the original sibling list, so no other sibling is dropped, duplicated or reordered |
| `ins_lands_once` | the inserted identity occurs exactly once in the result |
| `ins_keeps_sorted` | if the children of kind k are in non-decreasing key order, they still are after any insertion |

Production differential (`insert_sorted_differential`). Sibling lists have
length 0..3, drawn from {section, chapter} x labels {"1", "2", "2a", "10"}
(585 lists). Each is tried with every inserted (kind, label) of that domain,
for 4680 rows. The model key is the rank of production
`default_label_sort_key` over the label domain. On every row, the child
order from `si.ins` equals production `insert_sorted`.

Not modeled: the Roman-numeral run key (`_run_aware_sort_key_fn`),
jurisdiction sort keys, and the path walk to the parent.

## Migration lineage waves — `lineage.bend` (proved; production-differential)

`lineage.bend` transcribes `timeline_lineage.lineage_segments`, the owner
behind `timeline.current_address_from_migration_events` (AGENTS §1.6), and
`timeline_lineage.provision_lineage`. Addresses are paths of step codes.
The rules it models:
- one effective date is one wave;
- events after the query date are ignored;
- an event applies when its source is a prefix of the address held before
  the wave;
- the destination replaces that prefix (`replace_address_prefix`), so a
  chapter renumber carries its sections;
- two same-wave successors that disagree are a branch residual
  (production `LineageBranchAmbiguityError`);
- a later wave continues from the address reached so far;
- `provision_lineage` clips each address's versions to the occupancy
  window the lineage gives it.

| law | statement |
| --- | --- |
| `lineage_no_events` | with no events, the occupant stays at its address |
| `wave_ignores_other_source` | an event whose source is not a prefix of the pre-wave address does not touch the wave |
| `wave_ignores_after_query` | an event dated after the query date does not touch the wave |
| `wave_order_independent` | swapping two adjacent events, at any position, gives the same wave result: the event order is never a choice |
| `same_wave_chain_stays` | a same-date chain A -> B, B -> C leaves the occupant of A at B |
| `prefix_carries_descendant` | a renumber of the prefix f to t moves the occupant at f + r to t + r |
| `branch_is_terminal` | once a wave branches, no later wave resolves the branch into an address |
| `lineage_waves_compose` | walking m + n waves is walking m waves, then n waves from the address reached |
| `provision_unmoved_keeps_history` | with no events, the provision history is its own timeline through as_of |
| `move_date_repeal_stays_in_closed_window` | a repeal dated on the move date belongs to the window the move closes |
| `move_date_content_leaves_closed_window` | a content version dated on the move date does not belong to the window the move closes |

Production differentials:
- `lineage_wave_differential`: event lists of length 0..3 drawn from
  effective {2001, 2002} x source x destination over the one-step
  addresses section 1/2/3 (18 events, 6175 lists). The occupant starts at
  section 1 (the addresses are interchangeable in both the model and
  production), and as_of is none, 2001 or 2002. That gives 18525 rows, 520
  of them branch refusals.
- `lineage_prefix_differential`: two-level addresses (chapter 1/2, and
  chapter c / section 1/2), with same-level renumbers (20 per date). It
  covers every list of length 0..2 at effective {2001, 2002}, from the
  occupant of chapter 1 / section 1 and of chapter 1, at as_of none and
  2001. It adds every list of length 3 on 2001 from chapter 1 / section 1.
  That gives 14564 rows: 9544 stayed, 4456 moved, 564 branch refusals.
- `provision_lineage_differential`: sections 1/2/3, with event lists of
  length 0..2 (343). It uses 7 timeline assignments: the 6 permutations
  of three version histories, with content and repeal versions on the move
  dates, plus one assignment with section 3 absent. Every start is tried,
  at as_of none and 2000..2003. That gives 36015 rows. The version ids
  returned, in order, or the branch refusal are compared.

On every row the model equals production.

Production observations (findings report):
- O10: the FI timeline rekeying in `replay_products` uses a second
  resolver, `current_address_with_prefix_migrations_from_events` (pre-act
  frame, specificity order). It answers some same-date waves differently
  from the modeled owner. In one case both answer, with different
  addresses: chapter 2 -> chapter 1 plus 1:1 -> 2:2 gives 2:2 here and 1:2
  there. `frame.bend` (next section) models both resolvers for one wave.
- O11: `provision_lineage` emits no residual for a content version at the
  vacated address dated on the move date. The version belongs to no
  window.

Not modeled:
- facet, ordinal and compartment identity;
- cross-level events (a section moved to a chapter-level address);
- undated events;
- the witness event of a segment;
- the prefix/specificity resolver across several waves (`frame.bend`
  models it for one wave, O10);
- the tree-side move. The move itself has only the model-accounting
  differential (footprint, content conservation, vacated source) and the
  sorted-insertion laws.

## Same-wave frames and a canonical resolver — `frame.bend` (bounded-exhaustive; production-differential; no theorem)

One wave is the migration events of one effective date. Production has two
occupant resolvers for a wave (O10), and `frame.bend` transcribes both:
- `fr.exact` is `timeline_lineage.lineage_segments` for one wave (the
  relation behind `current_address_from_migration_events`). Every event
  whose source is a prefix of the pre-wave address proposes a successor.
  More than one distinct successor is `LineageBranchAmbiguityError`. A
  destination is read literally: the post-act frame.
- `fr.prefix` is
  `current_address_with_prefix_migrations_from_event_signatures` for one
  wave, without the FI label normalizer. It runs a same-source branch
  check, then applies the events that match the pre-wave address one
  after another, most specific first. Then an ancestor pass relabels the
  destination by same-wave events on its containers. A destination is
  read in the pre-act frame. Its refusals are a branch, a cycle
  (`LineageCycleError`) and, in the ancestor pass, a bare `ValueError`
  from `replace_address_prefix` (O13).

`fr.canon` is the single resolver proposed for the owner decision:
- the most specific event that moves the address gives the post-act
  reading `q` (its literal destination);
- relabelling `q` by the shallower same-wave events on its containers,
  deepest first, gives the pre-act reading `p`;
- `p == q`: answer `q`;
- `p != q`: refuse with `OFrame{p, q}`, a typed reason carrying both
  readings;
- a source given two different successors (an identity event included)
  is a branch refusal.

`fr.cls` classifies each row by the exact answer, the prefix answer and
canon. The claim is that class 9 (violation) never occurs:

| class | production | canon |
| --- | --- | --- |
| agree | both answer the same address | the same address |
| both_refuse | both refuse | refuses |
| frame_dependent | they differ | `OFrame{p, q}`, where every production answer is one of the readings: prefix answers `p` or refuses, exact answers `q` or refuses |
| exact_over_refuses | exact refuses, prefix answers | prefix's address |
| prefix_over_refuses | prefix refuses, exact answers | exact's address |
| branch | one refuses | branch refusal |

Production differential `frame_canonical_differential`, single waves of
same-depth renumbers:
- A: chapter / chapter-section, labels 1..3 (90 events). Every wave of
  0..2 distinct events, from chapter 1 and from 1/1 (8192 rows).
- B: part / chapter / section, labels 1..2 (84 events). Every wave of
  0..2 distinct events, from part 1, 1/1 and 1/1/1 (10713 rows).
- C: the B events, 4000 seeded waves of 3 distinct events, from the same
  three starts (12000 rows).
- D: the pinned O13 wave (1 row).

Labels are interchangeable in both resolvers, so starting at label 1 is
without loss of generality. Results over 30906 rows:
- `fr.exact` equals production exact on every row;
- `fr.prefix` equals production prefix on every row (refusals by class:
  exact 254 branch; prefix 222 branch, 27 cycle, 1 ValueError);
- the claim holds on every row: 30461 agree, 139 both_refuse, 144
  frame_dependent, 79 exact_over_refuses, 0 prefix_over_refuses, 83
  branch, 0 violations. The 445 rows that are not `agree`:

  | exact | prefix | canon class | rows |
  | --- | --- | --- | --- |
  | answers | answers, a different address (O10 case (a)) | frame_dependent | 80 |
  | answers | cycle | frame_dependent | 27 |
  | answers | ValueError (O13) | frame_dependent | 1 |
  | answers | branch | branch | 83 |
  | branch | answers | exact_over_refuses (nested event, frames agree) | 79 |
  | branch | answers | frame_dependent (nested event, frames differ) | 36 |
  | branch | branch | both_refuse | 139 |

- controls: putting exact in canon's place violates the claim on 80 rows,
  putting prefix there on 108. The claim is not vacuous.

Real FI ledgers (measured 2026-11-06 on master 219f94a95; scratch
evaluator, not part of the gate). The migration ledgers recorded by 54
sampled FI replays give 2473 (ledger, start) walks, one wave per
effective date. On every walk, the Bend exact walk equals production
exact and the Bend prefix walk equals production prefix. Canon agrees on
2471. The other 2 are the one real frame-dependent start found:
kuluttajansuojalaki 1978/38, `chapter:6/section:1a`, in the 1994-07-01
wave of act 1994/16. At that wave canon refuses with
`OFrame{p = chapter:11/section:1a, q = chapter:9/section:1a}`, and prefix
answers `p` while exact answers `q`. The census, the sample and the
clause witness are in the findings report (O10, round 6).

What this establishes, and what it does not:
- it is a bounded-exhaustive check on the stated domain (part C is a
  sample), plus a same-input production differential. It is not a general
  theorem;
- canon is a proposal. Whether a frame-dependent row should refuse, or
  take one frame, is the owner's decision. The real-corpus evidence is in
  the findings report (O10 census);
- not modeled: several waves (the walk is `lineage.bend`), the FI label
  normalizer, facets, ordinals, compartments, cross-depth events,
  `not_before` and `as_of`.

## Shadow checker over real replays — `shadow_check.py` (opt-in; evidence only)

`shadow_check.py` runs real Finland replays in-process on the host (through
`lv`) and observes, with `sys.setprofile`, every call to a production owner
that has a Bend kernel. It matches calls by code object, so calls through
any import alias are seen. Nothing in `src/` is changed or wrapped. Each
observed decision (inputs plus the production answer) is encoded as Nat
records, and the pinned Bend binary recomputes the answer in the offline
sandbox. Every decision is accounted for: either checked (model ==
production) or out of profile with a named reason. A checked disagreement
fails the run. For each owner that has a checked decision, one corrupted
production answer is also submitted, and it must be refuted (negative
control).

| production owner | kernel |
| --- | --- |
| `address_closed_profile_refusals` | `legal_state.bend` |
| `timeline_selection._select_active_version_after_scope_gate` | `rail.bend` |
| `operation_calculus.derive_operation_outcome` | `seam.bend` |
| `selected_legal_state_cut._select_locus` | `cut.bend` |
| `op_ordering._admit_same_moment_conflicts` | census only (no kernel input) |

Usage: `shadow_check.py <parent>@<as_of> ...`, or
`controlled:single@2100-01-01` / `controlled:dependent@2102-01-01`.

Measured on master 61954c2c8 (2023/127, 2024/716, 2009/1, 2010/1,
2015/1301, 2016/258 and 2002/738, official_consolidation):

- Every real replay refuses. The transparent-direct-section family refuses
  with `selected_legal_state_cut_unavailable` (`missing_checked_base_origin`,
  `history_not_compiled`). 2002/738 refuses at parent composition.
- Before refusing, the only modeled-owner decisions are 3 occupancy checks
  on 2023/127. All 3 agree, and the corrupted answer is refuted.
- The FI path never calls `derive_operation_outcome` or same-moment
  admission. Those two kernels have no real-replay subject.
- CONTROLLED subjects (not real replays): the test fixtures of
  `tests/test_selected_legal_state_cut.py` (`_capture` +
  `compute_selected_legal_state`). These give 17/17 selection decisions and
  5/5 in-profile cut-locus decisions in agreement; 1 locus is out of profile
  (a facet locus).

Honest limits: this is a bridge, not a check of production. With master
refusing before selection and apply, the real-replay coverage is 3
decisions. Selection is out of profile for territory, applicability,
expiring repeal placeholders, non-ISO expiries and equal effective dates
within one rail. The cut is out of profile for facet loci, crosswalk
reasons and base content mismatch. The checker is not part of any gate.

## Status of the laws added for the core architecture

| area | law(s) | status |
| --- | --- | --- |
| mutation boundary (§1.0) | `boundary_remove_explained`, `boundary_insert_explained`, `boundary_replace_rekey_explained`, `boundary_replace_same_key_explained` | proved; production-differential |
| migration (§1.6) | RENUMBER/MOVE | no law; model-accounting differential on production moves (footprint, content conservation, vacated source) |
| migration lineage (§1.6) | `lineage_no_events`, `wave_ignores_other_source`, `wave_ignores_after_query`, `wave_order_independent`, `same_wave_chain_stays`, `prefix_carries_descendant`, `branch_is_terminal`, `lineage_waves_compose`, `provision_unmoved_keeps_history`, `move_date_repeal_stays_in_closed_window`, `move_date_content_leaves_closed_window` | proved; production-differential (two-level paths, dated events, provision windows; the FI prefix/specificity resolver is not modeled, O10) |
| same-wave frames (§1.1, §1.6) | `fr.cls` claim (no law in LAWS.bend) | bounded-exhaustive, production-differential (both production resolvers for one wave; canonical resolver proposed, not adopted, O10/O13) |
| sorted insertion | `ins_length`, `ins_conserves_siblings`, `ins_lands_once`, `ins_keeps_sorted` | proved; production-differential (default label sort key) |
| transition protocol | `derive_*`, `seam_*` (8 laws) | proved; production-differential |
| transition protocol | `seam_stale_not_adopted` | proved; MODEL-ONLY (production enforces it by interface construction, not by a check: measured) |
| selection | `index_lookup_agrees`, `scoped_index_agrees` | proved; production-differential (production no-index scoped traversal diverges: disclosed) |
| zero-output vs unresolved | `derive_noop_requires_declaration` | proved; production-differential |
| same-instant planning (§1.7) | `conflict_symmetric`, `same_act_never_conflicts`, `plan_order_independent`, `conflict_withheld_without_precedence`, `precedence_winner_last`, `precedence_nonparticipant_withheld` | proved; production-differential (winner branch with real precedence claims) |
| same-instant buckets (§1.7) | `bucket_reorder_conserves`, `bucket_winner_op_last`, `bucket_unbound_withholds`, `bucket_bound_keeps_others`, `duplicate_winner_op_never_binds`, `claim_for_other_bucket_ignored`, `claim_order_independent`, `disagreement_stays_unresolved`, `ambiguous_identity_slot_withheld`, `ambiguous_bucket_participant_withheld` | proved; production-differential (one bucket of up to 4 ops; several buckets and claims; duplicate and missing op ids, O12) |
| temporary activation / cessation | `temporary_not_yet_before_activation`, `temporary_governs_in_window`, `cessation_is_background_selection` | proved; production-differential (two-rail selection) |
| PIT selection | `successor_on_instant`, `not_yet_before_instant`, `successor_persists`, `unresolved_never_successor`, `unknown_activation_never_not_yet`, `select_order_independent` | proved; MODEL-ONLY |
| commitment strength | `full_root_refines_v0`, `v0_conflates_restrict_start_date` | proved; production-differential |
| address-closed legal-state value | `produced_locus_partitioned`, `missing_locus_not_produced`, `stray_entry_not_produced`, `fragment_cannot_fill_full_slot` | proved; production-differential (positive occupancy and the body domain only) |
| address-closed legal-state value | `unresolved_locus_not_produced`, `fragment_fills_only_its_domain` (cross-domain half) | proved; MODEL-ONLY (V1 has no unresolved or negative occupancy and one fragment domain) |
| selected legal-state cut | `cut_inactive_before_instant`, `cut_at_most_one_selected`, `cut_equal_rank_selects_none`, `cut_base_retained_before_instant`, `cut_successor_on_instant` | proved; production-differential (per-locus relation) |

Nothing in this table is verified by CI: the gate stays opt-in (see
"Named proof gate").  "Production-differential" means bounded,
enumerated same-input agreement against the named production owner,
not a Python equivalence theorem.
