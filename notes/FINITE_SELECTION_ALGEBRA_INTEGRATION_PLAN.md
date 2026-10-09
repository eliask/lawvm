> **Status (2026-08-11):** Proposed, non-normative implementation plan.
> **Execution overlay:**
> `SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md` §§2, 4, 9, 17 governs
> independence terminology, launch order, owner reuse, and the executable
> FS-R1/FS-X1 tasks. In particular, production qualification uses a closed
> lower-level population plus I1 constraints; a selector-derived exact expected
> table remains parity evidence, not an independent owner.
> **Implementation status:** FS3--FS6 finite partitions, heterogeneous
> candidates, typed residual/precedence handling, source-bundle binding, an
> externally anchored RC0 universe checker, and an explicit legacy-to-finite
> parity crosswalk/report are present as evidence. Real FI/second-frontend
> corpus qualification and authority promotion remain open. Sweden's adapter
> now carries typed keeper-republication, extraction-revision, and corrigendum
> history with dependency revalidation; the finite expected index remains
> caller-owned and synthetic until FI and a second frontend supply real
> independent universes.

> **FS6 stop-boundary audit (2026-08-11):** FS6 shadow corpus qualification is
> not owner-ready at the current head. The FI production path owns a compiler
> candidate-account projection, while Sweden and UK own source/effect-row
> accounts; none supplies the independent finite question-surface cell domain,
> exhaustive applicability population, expected candidate/result-universe root,
> or selection-result account head required by the stage. Re-running the finite
> selector over those projections would therefore be self-parity, not
> independent qualification. The concrete owner contract is one typed
> frontend-owned dossier containing those four commitments plus source-witness
> and frontier residual bindings; until it exists, FS6 remains a retained
> blocker and no selector result, crosswalk, or source-account root is promoted
> to selection/replay authority.

> **Qualification guard (2026-08-11):** The finite RC0 checker now requires a
> separately supplied typed expected index in addition to its out-of-pack root
> anchor. If the expected universe is absent, or is the same index object as
> the claim, the checker emits `NOT_COMPUTED` with a typed blocker rather than
> invoking the production selector behind an “independent” label. The bounded
> one-cell fixture now hand-enumerates its expected candidate, row, and roots
> without calling the selector, and drives the checker through the production
> seam; it remains synthetic evidence only. FI/second-frontend corpus
> qualification and a genuinely independently produced broad expected universe
> remain open.

**Boundary-owner commitment guard (2026-08-12):** The finite-selection
partition roots now commit each typed boundary's complete `(token, axis,
owner_ref)` witness in addition to the derived cell intervals.  A boundary
owner is load-bearing temporal/account evidence; deriving identical cells from
two different owners must not make the datasets share a root.  The production
shadow regression is
`tests/substrate/test_finite_selection_shadow.py::test_boundary_owner_reference_is_committed_separately_from_derived_cells`.
This is an internal conservation/rederivation repair only: it changes no
selector result, public root contract, source policy, or replay/authority
semantics.

**Selection-checker result commitment guard (2026-08-12):** The RC0
candidate-universe, nested verification, and finite-selection checker result
carriers now each commit their typed status/issues/roots in a checker-owned
result root.  The production checker `valid` predicates require both the
nested and outer commitments to match, so post-construction status tampering
cannot remain a positive result.  Guard-liveness is pinned by
`tests/substrate/test_selection_universe_checker_rc0.py::test_checker_result_commitment_rejects_post_construction_status_tamper`,
`tests/substrate/test_finite_selection_shadow.py::test_finite_checker_result_commitment_rejects_post_construction_status_tamper`,
and the corresponding source/checker tests.  This is evidence-accounting
only; it does not add an independent finite-universe owner, public schema,
selection authority, replay authority, or AF3--AF6 capability.

**Multiple-blocker conservation guard (2026-08-12):** Finite blocked rows now
carry a canonical `FiniteBlockerSet` of typed records, each bound to the exact
candidate fact and (when applicable) its residual references.  Candidate and
row roots commit the complete set; `block_reason` remains only the explicit
`FINITE_BLOCKER_DISPLAY_RULE_ID` compatibility projection.  The independent
finite checker compares both row- and candidate-level blocker sets, so a
post-construction blocker tamper or a dropped incomparable reason is a typed
`BLOCKER_SET_MISMATCH`, not a lexical winner.  Guard-liveness and permutation
invariance are pinned by
`tests/substrate/test_finite_selection_shadow.py::test_incomparable_blockers_retain_exact_facts_and_residuals`,
`test_blocker_set_and_roots_are_permutation_invariant`,
`test_candidate_blocker_records_bind_their_exact_fact`, and
`test_finite_checker_rejects_tampered_blocker_records`.  This is a local
selection/evidence conservation repair; FI and second-frontend expected
universes, public schema, selection/replay authority, and AF3--AF6 remain
open.
> **Declared-surface guard (2026-08-11):** The FS5 checker now compares the
> externally supplied expected-index cell domain with the typed dataset
> question surface (`dataset.cells()`). An expected index that omits a
> declared cell therefore returns `MISMATCH` with
> `FINITE_SELECTION.DECLARED_CELL_DOMAIN_MISMATCH`, even when its copied
> metadata roots and trust anchor agree. This is an accounting guard only: it
> does not enumerate candidates, invoke the selector, or grant selection
> authority. The production-seam regression is
> `tests/substrate/test_finite_selection_shadow.py::test_checker_rejects_expected_population_that_omits_declared_cell`.
> **Declared-fact closure guard (2026-08-11):** The FS5 checker now binds
> every claimed and externally expected candidate record to the typed
> dataset-fact population. A copied expected index that carries a well-formed
> candidate set for a fact absent from `dataset.facts` (or mismatches that
> fact's node/rail witness) returns `MISMATCH` with
> `FINITE_SELECTION.CANDIDATE_POPULATION_MISMATCH`; row/candidate/root parity
> cannot make the escaped fact disappear from accounting. This is a bounded
> checker-local conservation guard: it does not derive eligibility, invoke the
> selector, add a source/universe owner, or grant selection/replay authority.
> The production-seam regression is
> `tests/substrate/test_finite_selection_shadow.py::test_checker_rejects_typed_candidate_that_escapes_declared_fact_population`.
> **Typed checker-input guard (2026-08-11):** The RC0 candidate-universe
> checker now rejects an exact-shaped lookalike object before dereferencing
> roots or deriving a verification result; the semantic boundary requires the
> exact `SelectionCandidateUniverseCheckInputRC0` carrier. The valid typed
> fixture remains unchanged, and the negative lookalike regression exercises
> the production checker seam. This is a shape/conservation repair only: it
> adds no external-universe owner, schema, selection, or replay/mutation
> authority.
> **Typed source-bundle adapter (2026-08-11):**
> `FiniteSourceBundleBinding.from_bundle` now accepts the closed
> `SourceBundleVersion` carrier at its semantic boundary and rejects lookalike
> objects at runtime; the local import remains cycle-safe. This is a
> type/shape repair only and does not select a source or promote bundle roots
> into legal-state authority.
> **FI production-owner audit (2026-08-11):** The real FI
> `process_muutoslaki` path emits only the bounded
> `compiler_emitted_interpretations` account.  It exposes no independently
> owned finite applicability census, question-surface cell domain, or account
> head.  The frontend now has `pilot_candidate_universe_checker.py`, an
> evidence-only adapter that names nine required external commitments (finite
> question-surface cell domain, account head, occurrence account, pre-lowering
> population, source-witness set, candidate-set root, all three candidate
> lanes, selected claim, and frontier residuals).  With no external carrier it
> returns `NOT_COMPUTED` and retains every missing-owner residual; the
> finite-cell blocker is distinct from the compiler candidate-account
> commitments, so a producer status cannot be mistaken for a declared finite
> surface.
> `tests/test_fi_candidate_qualification.py::test_real_production_candidate_path_reports_missing_external_universe_owner`
> drives this through `process_muutoslaki`.  The
> adapter has no `from_account` constructor and never invokes the selector or
> re-derives authority from source text.  FI corpus census ownership, a
> second-frontend census, and any public/schema promotion remain open.
> **Sweden second-frontend audit (2026-08-11):** The production Sweden
> source-history path now has a bounded read-only cross-plan report at
> `sweden/second_frontend_qualification.py` and
> `tests/test_sweden_second_frontend_qualification.py`. It proves only the
> typed source-account head/correction evidence already owned by that frontend;
> it emits exact blockers for the missing finite applicability population,
> externally derived expected candidate/result universe root, and selection
> result account head. It never treats the source-account head as a candidate
> universe or invokes the selector. Sweden remains a second-frontend hold for
> FS6.
> **UK second-frontend audit (2026-08-11):** The real archive-backed
> `load_effects_for_statute_from_archive("ukpga/1978/30")` path is covered by
> `uk_legislation/second_frontend_qualification.py` and its production-path
> test. It records only typed `UKEffectRecord` source-row evidence. The
> `uk_candidates.py`/`CandidateSetCoverage` surfaces are saved-bench/frontier
> projections, not an independently owned applicability universe, expected
> universe root, or selection-result account head. The report retains exact
> `UK.FINITE_*_OWNER_MISSING` blockers and never calls the selector/replay or
> promotes source-row roots into legal-state identity. UK remains blocked for
> FS6 pending those independent owners.
> **Planning basis:** committed LawVM head `076cc4cd1`; candidate patch
> SHA-256 `6520c18a0c72ebb168aaaf8d8bcdec4b667f967014320cf54560bd7cd65f53b6`,
> originally designed against `3423de5d7`. The candidate is design evidence,
> not a schema source or replay/certificate authority.
> **Source artifact:** `.tmp/lawvm_finite_selection_algebra_v1.patch.txt`
> (byte-identical to the patch inside `.tmp/finite_selection_algebra/`).

# Finite Selection Algebra — Integration and Delegation Plan

## 1. Decision

LawVM should incorporate the candidate's central design: selection is a total,
independently checkable function over a finite declared question surface. It
should do so by evolving the current substrate selection owner, not by landing
the candidate's parallel schemas or importing its reference implementation.

The target promotion chain is:

```text
typed applicability and residual facts
  -> exact horizon-relative candidate population
  -> outcome-neutral selection cell
  -> policy-derived total result
  -> independently derived candidate/result universe roots
  -> checker result under externally supplied expected roots
```

This plan strengthens the `selection` and `certificate` waists. It does not
select legal meaning from raw text, grant replay authority, certify source-to-op
derivation, or freeze a new public schema.

## 2. Current owners and non-owners

Production work reuses these owners:

- `src/lawvm/substrate/selection.py`: scope predicates, applicability facts,
  candidates, candidate sets, rows, profiles, and sparse universes;
- `src/lawvm/substrate/selection_certification_rc.py`: the current narrow,
  externally anchored, observation-only singleton verifier;
- `src/lawvm/substrate/checker.py`: maintained L0/L1 pack checks;
- `tests/fixtures/certificate_checker_model/`: banked L3 trace and structural
  envelope checker models retained as independent test evidence, not production
  owners or an admission route;
- `src/lawvm/core/timeline_selection.py`: typed temporal ambiguity and
  precedence behavior;
- `src/lawvm/core/materialization_universe.py`: declared PIT/materialization
  population identity;
- `src/lawvm/substrate/canonical_json.py` and `roots.py`: canonical bytes and
  domain-separated roots.

The candidate `scripts/finite_selection_algebra_reference.py` remains an
out-of-tree differential oracle. It is not a production selector, checker, or
canonical hash owner. Its lexical choice of a single blocker is specifically
not adopted.

`substrate/selection.py` is the canonical owner for finite question-surface
cells and candidate/result accounting. `core/timeline_selection.py` remains the
typed temporal/applicability adapter; it is not a second selector. The
materialization-universe root is a separate PIT population commitment. No cell,
candidate, or source-account root may be conflated with it without a named
profile binding and cross-plane test.

## 3. Adopt, adapt, bank, reject

| Candidate design | Disposition | LawVM interpretation |
|---|---|---|
| Finite Cartesian question surface | Adopt | Enumerate only axes required by a declared selection claim and horizon. |
| Outcome-neutral cell identity | Adopt | Cell identity contains query coordinates only; result changes alter the row/root, not the cell id. |
| Exact candidate population | Adopt | Both missing and surplus candidates fail verification; rejected/future/superseded facts remain accounted. |
| Half-open effect/account partitions | Adapt | Derive boundaries from typed temporal/account events owned by current timeline carriers. |
| Omitted constrained scope is ambiguous | Adopt | Preserve required dimensions even for a singleton surviving candidate. |
| Supplied scope uses governed subset semantics | Adapt | Pin semantics per registered profile and current `ScopePredicate`; do not generalize from one jurisdiction. |
| Residual effects are policy-derived | Adopt | A row cannot carry a trusted `blocks` or `permits` bit. |
| Precedence is a partial order | Adopt | Preserve incomparable maxima; no list, hash, source-id, or lexical fallback. |
| Proof-bearing override edges | Adapt | Reuse typed precedence evidence and dependency heads; register exact proof kinds before use. |
| Candidate and result universe roots | Adopt | Derive separately and verify against expected roots outside the checked pack. |
| `clean_eligible` as certificate eligibility only | Adopt | Never fold it into a certificate or public-truth verdict. |
| Candidate schema names and hash domains | Bank | No vNext public identity until crosswalk, parity, and owner ratification. |
| Reference selector in production | Reject | It would duplicate the current selector and canonical hashing. |
| Lexical selection of one blocking reason | Reject | Return the full typed blocking set or apply an explicit policy order. |

There is currently no generic proof-bearing override-edge carrier. Until one is
owner-ratified, overrides remain frontend/profile-local observations or typed
residuals; they do not create a portable core authority mechanism.

## 4. Required semantic decisions before code

### 4.1 Exact cell coordinate

The first implementation record must decide which dimensions are semantic for
each profile. The candidate proposes address, branch, profile, scope query,
effect interval, and account interval. LawVM also has authority regime,
expression/language, materialization universe, and source/account heads. These
must not be added reflexively to one universal key.

For each dimension record one of:

- identity-bearing coordinate;
- profile constant committed through `profile_root`;
- evidence-only witness;
- excluded with a proof that it cannot change the result.

Changing that classification later requires a versioned cell-id crosswalk.

### 4.2 Candidate-population owner

The producer of potential applicability facts and the checker that verifies
population completeness must be distinct enough for the exact claim. A
selector cannot prove its own input census merely by hashing the rows it was
given. The plan therefore requires a declared population derivation rule and an
external expected population/universe root.

### 4.3 Temporal and account partition ownership

Partition boundaries come only from typed facts/events already owned by the
timeline/account waists. The selection layer may enumerate boundaries; it may
not re-scan source text or infer dates from projections. The missing shared seam
is an explicit `SelectionPartitionInput` adapter with a typed unresolved-
boundary residual; no implementation may hide this seam behind strings.
Unknown, contingent, or unsupported boundaries yield a typed blocked/not-
computed cell family.

### 4.4 Multiple blockers

One cell may be blocked for several incomparable reasons. VNext retains a
canonical set of blocking reason records. A later public projection may rank
them for display, but that ordering is not the semantic result.

## 5. Work stages

### FS0 — Current-head decision and identity inventory

Primary seam: current substrate selection objects and every persisted/public
consumer.

Work:

1. inventory current selection schema ids, root domains, identity fields,
   producer/consumer sites, and public compatibility promises;
2. map each candidate field/law to `reuse`, `extend`, `crosswalk`, or `reject`;
3. enumerate current cells that are outcome-derived or omit constrained
   dimensions;
4. identify the smallest real claim supported by RC0 and its exact external
   trust anchor.

Output: a typed crosswalk design and one bounded RC0 parity subject. RC0 means
only “the externally anchored singleton candidate/result pack for its registered
subject verifies”; it does not prove complete selection, temporal semantics, or
source-to-operation correctness. No new carrier or emitted schema lands in this
stage.

Stop if the inventory reveals two active production selection owners or an
unregistered public hash contract. Resolve ownership before proceeding.

### FS1 — Candidate-law differential harness

Primary seam: existing canonical JSON/root functions and current RC0 selection.

Build a test-only adapter that projects the supported RC0 lane into neutral
candidate-law inputs. The adapter is observation-only and produces a typed
parity report with every unsupported field/cell retained as a residual.

Parity criteria:

- canonical JSON and named-root primitives agree for the admitted value domain;
- supported RC0 cells have identical candidate membership and disposition;
- input ordering cannot change cell ids, candidate roots, or result roots;
- candidate shortfall and surplus are both detected;
- the adapter emits zero replay, certificate, or public-claim authority.

Bank trigger: if parity requires recreating a generic selector beside
production, retain only the discriminating vectors and delete the adapter.

Deletion trigger: remove the adapter after the production vNext path owns the
same laws and its retained fixtures drive that path directly.

### FS2 — Outcome-neutral cell and total result carriers

Primary seam: `substrate.selection`.

Add the smallest internal typed carriers needed for:

- a closed cell coordinate;
- a result independent of cell identity;
- a canonical set of blocking reasons/required dimensions;
- a complete accepted/rejected candidate account.

Producer-authored fields such as `complete`, `eligible`, `status`, `blocks`,
and `permits` are evidence only. The checker derives disposition from typed
facts and policy; it never trusts those fields as authority.

Keep existing public row ids stable. Emit an internal old-to-new crosswalk and
prove that RC0 result semantics are unchanged. Unknown status, dimension, or
profile values reject with distinct diagnostics.

No schema/version/hash freeze occurs here.

### FS3 — Finite universe derivation

Primary seam: `selection` plus typed timeline/materialization universe inputs.

Implement bounded interval/cell derivation from declared horizons and typed
event boundaries. Prove:

- partitions cover the declared horizon exactly;
- cells do not overlap;
- every declared coordinate has exactly one result;
- every potential fact is owned in each relevant population;
- contingency/unknown boundaries remain typed residuals;
- scope refinement cannot silently turn ambiguity into selection.

Closed scope schemas do not prove runtime support. A dimension stored by
`ScopePredicate` but not evaluated by the named adapter remains an explicit
unsupported-dimension residual/block until its owner exists.

First production scope stays one work, one branch, one registered profile, and
one source/account horizon. Cross-work/corpus enumeration comes later.

### FS4 — Heterogeneous candidates, residual policy, and precedence

Primary seam: registered selection profiles and core precedence evidence.

Add candidate families one at a time. Each family requires a producer, a
population completeness proof, profile disposition, negative witness, and a
real corpus case. Implement partial-order maximality without totalizing
incomparable candidates. Exceptional overrides bind exact subjects, proof ids,
policy roots, and dependency heads.

Strict selection blocks on:

- unregistered residual disposition;
- missing constrained scope;
- incomplete candidate population;
- incomparable live maxima;
- malformed/unknown temporal basis;
- missing expected universe root.

### FS5 — Independent universe checker

Primary seam: substrate checker/certificate checker, not the compiler.

The checker independently derives and verifies:

- declared cell universe cardinality and identity;
- candidate population per cell;
- policy-derived candidate disposition;
- selected/absent/ambiguous/blocked result;
- candidate-universe root;
- selection-result-universe root;
- external expected-root equality.

It imports no frontend parser, replay engine, or saved projection. Mutation
tests must reject deleted, added, duplicated, re-keyed, and coherently re-rooted
cells when the external anchor is unchanged. The checker also rejects an
externally supplied expected index whose cell domain omits a cell from the
declared typed Cartesian question surface; this closes the expected-population
accounting seam without making the checker a selector.

### FS6 — Shadow corpus qualification and controlled migration

Run the current and vNext selectors side by side over frozen, explicitly scoped
FI and second-frontend populations. Every delta is classified as:

- current-selector deterministic defect;
- vNext defect;
- schema/crosswalk discrepancy;
- newly exposed source/manual frontier;
- intentional profile difference.

Promotion requires zero unexplained deltas, stable resource bounds, a complete
old-to-new crosswalk, and owner ratification of any public schema/root change.
Legacy readers remain supported or fail with an explicit migration diagnostic.
The qualification also includes source-root cache eviction/lifecycle checks and
exact corpus/test paths for the FI and second-frontend witnesses.

## 6. Delegation map

All lanes pin the same exact base commit and use separate worktrees. Merges are
serialized.

| Lane | Owned region | Forbidden region | Deliverable |
|---|---|---|---|
| FS-A inventory/adjudication | selection specs, schema/consumer inventory, decision record | production writes | current-owner and identity crosswalk report |
| FS-B differential oracle | new test-only adapter and finite vectors | `src/lawvm/**` semantic behavior | parity report plus deletion trigger |
| FS-C carrier/selector | `substrate/selection.py` and tightly scoped new helper | checker, frontend replay, authority carriers | internal cell/result/partition implementation |
| FS-D independent checker | substrate checker/certificate checker tests and checker-local code | selector implementation and frontend parsers | mutated-pack and exact-universe verification |
| FS-E frontend witnesses | one FI and one second-frontend adapter/corpus fixture | shared selection schemas and FI apply waist | real population evidence and delta account |
| FS-F adversarial review | read-only integrated diff | all writes | reliance-safety and hidden-total-order review |

One writer owns `substrate/selection.py` during FS-C. Checker and frontend lanes
stop rather than reaching into that file.

## 7. Test and evidence matrix

Each promoted family includes:

1. synthetic unit: intervals, scope, residual disposition, precedence, and
   exact candidate membership;
2. production-path liveness: a known missing/surplus/incomparable input reaches
   the real selector/checker diagnostic;
3. real-corpus regression: the motivating FI case;
4. second-frontend witness: a distinct temporal/scope shape;
5. negative case: nearby valid shape does not acquire ambiguity or precedence;
6. strict-profile case: uncertainty blocks while its typed selection result and
   rejection record remain emitted;
7. no-leak case: candidate/reference-model markers never reach `LegalAddress`,
   timelines, replay, persisted public rows, or user text;
8. permutation/metamorphic checks: input order and hash seed do not matter;
9. no-duplicate-decision-path check: the finite selector owns cells/results and
   `timeline_selection` only supplies typed temporal facts;
10. tamper checks: deletion, surplus, duplicate, outcome-key substitution,
   profile swap, and coherent re-rooting under a stale external anchor;
11. performance bound: finite enumeration stays bounded by the declared
    horizon/product, with an adversarial high-boundary fixture.

## 8. Cross-plan dependencies

- Canonical operation occurrence identity should settle before operation-backed
  candidate ids are frozen.
- Source-manifestation correction accounting should settle before source/account
  heads become durable cell coordinates.
- Authority/finality consumes selection proof results but cannot be inferred
  from them.
- Public-claim evaluation may expose an explicitly owner-ratified observation/
  certification claim only after FS5; selection verification never implies
  authority or public truth by name alone.
- CNF consumes a selected state/context and therefore follows selection; CNF
  equality never feeds selection authority.

## 9. Escalation and stop conditions

Owner adjudication is required before:

- changing a persisted/public selection id, schema, or root domain;
- deciding that authority regime or expression/language belongs in every cell
  identity;
- activating certificate eligibility from vNext results;
- accepting a precedence override proof kind as portable.

Escalate to the owner-mediated highest-regret review only if independent review
cannot resolve an irreversible public identity/schema fork. Continue all
reversible parity, inventory, and test work asynchronously.

Stop the tranche if it needs a second generic selector, trusts a row-authored
disposition, derives a temporal boundary from text/projection, or cannot name an
external expected universe root.

## 10. Definition of done

Finite selection is integrated when `substrate/selection.py` is the one
canonical production selector, `core/timeline_selection.py` is only its typed
temporal adapter, and one independent checker implements the admitted finite
laws; every declared cell and candidate is accounted; ambiguity and blockers
remain first-class; RC0 has a total verified crosswalk; two frontends hold;
source-root lifecycle, tamper, and guard-liveness tests fire (including rejection
of an incomplete expected cell domain); no reference-model code is imported by
production; and any public schema change has been explicitly ratified and
documented. The FI and second-frontend external universes remain owner-missing,
so this guard does not close FS6 qualification or authorize selection/replay.
