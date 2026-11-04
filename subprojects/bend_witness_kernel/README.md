# bend_witness_kernel — experimental Bend 2 witness kernel (no production authority)

Machine-checked model of LawVM's witnessed-mutation kernel: immutable
labeled trees, raw-key spines, bind/write/diff/partition/blocking
residuals. EXPERIMENTAL — production `src/lawvm/` remains the semantic
authority; nothing here has production authority.

## Layout

- `kernel.bend`  — typed carriers (Tree/Step/Edit/Bind/WriteResult),
  resolution, write, observed diff, partition, replay, and the enforced
  input profile (`in_profile`, `apply_guarded` -> `Rejected` terminal).
- `LAWS.bend`    — the ten human-owned law statements.
- `PROOF.bend`   — machine-checked proofs for all ten laws.
- `checks.bend`  — executable witnesses (incl. norm-collision ambiguity,
  nested spine, positional-reorder coarseness, RTRejected/RTWritten).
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
    python3 diff_harness.py        # -> 8/8 cases match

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
- **Confinement domain**: `confined_{replace,remove,insert}` are proved
  under `wf` (proper K/E chains, N children) + `unique_walk` +
  `nodup_spine` (no duplicate sibling keys at any level along the spine).
  Duplicate-key spines are an explicit unproved domain.
- **eId-stable reorder**: the model diff is positional; on hand-built
  reorders it is coarser than production's stable-eId pairing (blocking
  over-approximation). `ws`-produced trees never reorder, so the proved
  theorems are unaffected; `checks.bend` shows the coarse case honestly.
- **No Python equivalence theorem**: correspondence is by construction +
  differential witnesses only. `partition_total`/`replay_total` prove
  totality of the account, not bucket correctness (named as such).
