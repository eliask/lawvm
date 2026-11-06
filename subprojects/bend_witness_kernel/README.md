# bend_witness_kernel — experimental Bend 2 witness kernel (no production authority)

Machine-checked model of LawVM's witnessed-mutation kernel: immutable
labeled trees, raw-key spines, bind/write/diff/partition/blocking
residuals. EXPERIMENTAL — production `src/lawvm/` remains the semantic
authority; nothing here has production authority.

## Layout

- `kernel.bend`  — typed carriers (Tree/Step/Edit/Bind/WriteResult),
  resolution, write, observed diff, partition, replay, and the enforced
  input profile (`in_profile`, `apply_guarded` -> `Rejected` terminal).
- `LAWS.bend`    — the 24 human-owned law statements.
- `PROOF.bend`   — machine-checked proofs for all 24 laws.
- `checks.bend`  — executable witnesses (incl. norm-collision ambiguity,
  nested spine, positional-reorder coarseness, cone-domain dup cases,
  strict-ancestor emission, and conservative-vs-exact divergence).
- `kernel.bend` also defines `diff_positional`/`diff_pos` — the exact
  positional report (no duplicate-key collapse).  MODEL-SIDE: not
  independently proven to equal production/Python/legal actual change.
- `diff_harness.py` — differential check vs production `tree_ops`.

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
    uv run python diff_harness.py  # -> all checks passed (production side on host)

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
    `True{}`, `8/8`) deviates -> exit 1, with command stderr printed.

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
through `_lcode` and was dead domain).
