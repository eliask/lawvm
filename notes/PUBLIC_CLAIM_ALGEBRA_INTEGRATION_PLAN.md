> **Status (2026-08-11):** Proposed, non-normative implementation plan.
> **Execution overlay:**
> `SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md` §§2, 4, 11, 17 governs PC-R1,
> persistence design, and schema graduation. Existing evaluation and lifecycle
> algebras are reused for one experimental checked-transition atom; durable
> storage and outward wording remain later reviewed/owner-gated decisions.
> **Implementation status:** declaration/evaluation/lifecycle carriers,
> implication validation, exact-context and public-schema descriptor binding,
> dependency disclosure, rebuildable reports/projections, and bounded lifecycle
> queries are present as evidence/projection only. The CNF replay-dossier
> preflight now records real materialized replay evidence and emits typed
> missing selected-state/context/account-head blockers; it does not enter public
> CNF evaluation until those owner bindings are complete. FI/UK qualification
> remains replay-level until selected-state/account-head owners are wired;
> public schema freeze and proof-owner activation remain open. The real FI
> replay dossier now feeds a context-bound public dependency adapter: missing
> dossier owners are surfaced as a public `BLOCKED` atomic result, while a
> future dossier-qualified projection remains `NOT_COMPUTED` until the
> independent CNF checker is bound. The replay dossier is a read-only evidence
> boundary for real FI products; missing CNF selected-state/account-head owners
> remain typed blockers rather than public claim failures or guessed values.
> The CNF owner-frontier report may retain an explicitly supplied selected-state
> commitment for exact evidence re-binding, but this does not make the dossier
> a checker result, public schema decision, or replay authority.

**Projection rejection-lane conservation guard (2026-08-11):**
`project_public_claim_report` now retains each
`PublicClaimEvaluationRejection` as a typed `CLAIM_REJECTED` surface residual
referencing the exact rejection id. It does not synthesize a result or public
sentence for the rejected claim, and it no longer misclassifies that claim as
an unrepresented projection row. The production-path witness is
`tests/test_public_claim_surface.py::test_projection_report_retains_typed_rejection_lane_as_residual`.
This closes a projection conservation gap only; it grants no schema,
evaluation, lifecycle, replay, or mutation authority.

**Consumer-crosswalk descriptor-root guard (2026-08-11):**
`qualify_public_schema_projection` now checks a supplied consumer crosswalk's
descriptor root and version against both the registered descriptor and the
exact projection schema binding. A matching schema id and registry root can no
longer conceal a stale descriptor commitment. The guard is pinned by
`tests/test_public_claim_integration.py::test_crosswalk_descriptor_root_is_bound_to_registered_projection_schema` and remains a blocked, read-only schema audit.

> **Sweden second-frontend audit (2026-08-11):** The production Sweden
> source-history path is exercised by the bounded report
> `sweden/second_frontend_qualification.py` and
> `tests/test_sweden_second_frontend_qualification.py`. No exact-context
> public-claim evaluator result, append-only claim lifecycle owner, or
> owner-ratified public schema descriptor/registry is exposed there. These are
> retained as distinct `SE.PUBLIC_*_OWNER_MISSING` blockers; no source-account
> root is promoted to a public claim or schema, and PC-F remains a second-
> frontend hold.
> **UK second-frontend audit (2026-08-11):** The archive-backed UK effect-feed
> path is covered by `uk_legislation/second_frontend_qualification.py` and its
> real-fixture test. No exact-context public-claim evaluator result,
> append-only claim context/result lifecycle owner, or owner-ratified public
> schema descriptor/registry is exposed there. These remain distinct
> `UK.PUBLIC_*_OWNER_MISSING` blockers; source-row roots stay evidence only,
> and no public schema is frozen or promoted into replay authority.
> **Planning basis:** committed LawVM head `076cc4cd1`; candidate patch
> SHA-256 `f6598a6f33ba93db3a87b38e56cbe1203815f692f7a18c9303d0ee6baf117836`,
> designed against `3423de5d7`. This plan does not declare a new public claim,
> freeze a public schema, or turn a checker/evidence result into replay authority.
> **Source artifacts:** `.tmp/lawvm_public_claim_algebra_v1.patch` and its
> companion `.zip` delivery.

**2026-08-11 schema-owner audit evidence:** The existing descriptor/registry
owner is `src/lawvm/core/public_claim_surface.py` and remains a typed,
non-authorizing projection seam.  It now exposes the narrow read-only
`qualify_public_schema_projection` audit: a real `PublicClaimProjection` is
checked against its exact registry binding, an optional typed
`PublicSchemaConsumerCrosswalk`, and the root produced by the existing
projection rebuild path.  Because the current descriptor type has no
owner-ratification/status field, the audit retains
`SCHEMA_OWNER_RATIFICATION_MISSING` as a typed blocker; it never infers an
owner from a root, consumer list, evaluator verdict, or confidence.  The
focused production-path tests
`tests/test_public_claim_integration.py::test_real_projection_consumer_retains_schema_owner_frontier`
and `::test_crosswalk_is_checked_but_does_not_ratify_schema` pass (8 tests in
that file); focused Ruff and Ty checks pass.  Both tests assert
`schema_freeze=False`, `authorizes_mutation=False`, and
`replay_authorized=False`.  PC7/public schema freeze therefore remains open;
the evidence is an audit of the missing owner/crosswalk links, not a schema
decision.

**Schema descriptor/registry commitment rederivation guard (2026-08-11):**
`check_public_schema_registry` now re-derives each descriptor root from its
typed body, and `qualify_public_schema_projection` re-derives the registry
root from those descriptor bodies before treating the registry as exact
owner-frontier evidence.  Stale descriptor or registry commitments remain
typed `SCHEMA_DESCRIPTOR_ROOT_MISMATCH`/
`SCHEMA_REGISTRY_ROOT_MISMATCH` blockers.  Without a
`PublicSchemaBoundaryRatification`, the qualification report remains
`BLOCKED_OWNER_FRONTIER` with `schema_freeze=False`,
`authorizes_mutation=False`, and `replay_authorized=False`.  When a named
boundary ratification supplies owner, exact version policy, consumer census,
migration evidence, and rebuild proof that check closed against the
registry/crosswalk/rebuild roots, the report may become `OWNER_RATIFIED`
for that boundary only (`schema_freeze=True` locally; still no mutation or
replay authority).  The production witnesses are
`tests/test_public_claim_integration.py` (frontier retention) and
`tests/test_public_schema_ratification.py` (landed projection owner +
census/version/rebuild falsifiers).
This is a bounded schema-governance repair; it does not invent a universal
schema owner, alter claim/result identity, or cross into replay/authority
semantics.

**Atomic-result and CNF/dossier integrity guards (2026-08-11):** The public
evaluator waist now re-validates the exact typed body and re-derives each
`AtomicClaimResult.result_id` before matching a policy-selected evaluator
contract; a stale commitment or post-construction tuple/list tamper is
retained as `RESULT_ROOT_MISMATCH` and cannot support a positive claim.  A bare
independent CNF `VERIFIED` result likewise remains `NOT_COMPUTED` until a
checker-owned exact context/profile/certificate crosswalk exists.  Finally,
`ClaimContext.context_id` is rederived before the composite evaluator runs, so
mutated bindings cannot reuse an old atomic result; the composite retains a
typed `CONTEXT_ID_MISMATCH` result instead.  The CNF replay-dossier adapter
re-derives both dossier and qualification roots before consuming context or
blocker rows and emits typed `INVALID` residuals
on mismatch.  These guards preserve evidence/rejection accounting only and do
not freeze a public schema or grant authority.  Production witnesses are
`tests/test_public_claim_evaluation.py::test_assess_atom_rejects_stale_atomic_result_commitment`,
`tests/test_public_claim_evaluation.py::test_evaluate_claim_rejects_tampered_atomic_carrier_at_production_waist`,
`tests/test_public_claim_evaluation.py::test_evaluate_claim_rejects_stale_context_commitment_before_atom_assessment`,
`tests/test_cnf_checker.py::test_checker_result_maps_through_public_claim_adapter_without_authority`,
`tests/test_cnf_checker.py::test_public_cnf_adapter_rejects_forged_verified_result_without_context_owner`,
and
`tests/test_cnf_replay_dossier.py::test_public_dossier_adapter_rejects_stale_dossier_root`.

The CNF branch additionally requires the independent checker's own typed
`result_root` to rederive before mapping status to a public atom; this is an
integrity check on evidence, not a checker-context or schema ratification.

**Evaluation-row body binding guard (2026-08-11):** The projection binding
seam now compares the supplied evaluation's complete semantic body with the
report row selected by its committed `evaluation_id`.  A stale id whose row
body has been tampered with yields the typed
`PUBLIC_CLAIM.REPORT_EVALUATION_BODY_MISMATCH` residual instead of projecting
caller-supplied wording or verdict fields.  This is a report-conservation and
rebuildability guard only; lifecycle status remains a separate axis and the
binding remains non-authorizing.  The production negative witness is
`tests/test_public_claim_surface.py::test_binding_rejects_semantically_tampered_row_with_stale_id`.

**Canonical report partition guard (2026-08-11):** The public evaluation
factory `evaluation_report` now validates its exact typed carriers and requires
every declaration-manifest claim to be represented in exactly one lane: an
evaluation row or a typed rejection.  Unknown, missing, row/rejection-overlap,
and stale `claim_body_hash` entries are rejected with the named
`report_claim_accounting_mismatch` diagnostic before a report root is emitted.
The synthetic two-claim row-plus-rejection witness and strict negative cases
are in `tests/test_public_claim_evaluation.py` (13 tests pass); focused Ruff and
Ty checks pass.  This closes a constructor/report conservation gap only; the
lower-level report carrier remains evidence/projection-only and no schema,
authority, or replay behavior is changed.

**Atomic-result typed-waist guard (2026-08-11):** `assess_atom` now admits
only an exact `PublicClaimPolicy`, `AtomicClaimKind`, and sequence of exact
`AtomicClaimResult` carriers before evaluator matching.  A lookalike result is
rejected with `PublicClaimEvaluationError` rather than being dereferenced as
semantic input or silently ignored.  The full `evaluate_claim` production
path is pinned by
`tests/test_public_claim_typed_boundary.py::test_evaluate_claim_rejects_lookalike_atomic_result_at_typed_waist`;
focused public-claim tests (22 passed), Ruff, and Ty checks pass.  This is a
typed-boundary/guard-liveness repair only: it changes no claim schema,
evaluator authority, lifecycle status, public wording, or replay behavior.

**Lifecycle duplicate-row root conservation guard (2026-08-11):** lifecycle
projection now derives its evaluation root from the retained typed evaluation
tuple rather than the event-binding lookup map.  A duplicate evaluation row
continues to emit `DUPLICATE_EVALUATION` and now produces a distinct ledger
root, instead of silently hashing identically to a clean projection.  This is
an evidence/root conservation guard within PC4 only; it adds no persistence,
schema freeze, authority, replay, or lifecycle-status semantics.

**AF2-to-public blocker adapter evidence (2026-08-11):** The AF0--AF2
`IndependentVerificationReport` now has one explicit public-evaluation adapter,
`evaluate_authority_verification_fact`, for the
`INDEPENDENT_RECONSTRUCTION_VERIFIED` atom.  It binds the expected subject,
expected account scaffold, and verifier input root to exact
`ClaimContext` fields, checks the report root before consuming it, and carries
the report's typed residual/status codes as evidence.  An intact report is
always `BLOCKED`, including a directly constructed empty-residual
`VERIFIED`-shaped report; stale report/context roots are `INVALID`.  The real
production path is covered by
`tests/test_public_claim_evaluation.py` from
`IndependentTransitionVerifier.check` through `evaluate_claim`, plus stale
root/context and forged-verified adversarial witnesses.  This is the bounded
PC2/PC6 crosswalk: AF2 remains model-only and no canonical account,
independent-observation, source-head, active-admission, replay, authority,
durable store, or public schema owner is inferred.  PC5 may project the
blocker as evidence, but PC7/public schema freeze remains blocked.

**Public evaluator typed-waist guard (2026-08-11):** `evaluate_claim` and the
manifest-root, source-availability, and artifact-integrity adapters now require
exact runtime carrier types for their manifest/context/policy/rule/lifecycle,
evaluator, and observation inputs. Structural lookalikes cannot synthesize an
`ESTABLISHED` public fact; full production-path rejection witnesses are in
`tests/test_public_claim_typed_boundary.py::test_public_evaluator_helpers_reject_structural_lookalikes`.
The guard changes no claim schema or authority semantics.

**Implication context-projection witness (2026-08-11):** PC3 implication
checking now requires a typed `PublicClaimContextProjection` witness whose
content-addressed root commits the exact antecedent context, consequent
context, and implication rule. The existing edge hash is treated as a
reference only: an omitted witness emits
`PUBLIC_CLAIM.CONTEXT_PROJECTION_MISSING`, and a witness for another
antecedent context emits `PUBLIC_CLAIM.CONTEXT_PROJECTION_MISMATCH`; no
same-context fallback is selected. Positive and wrong-context witnesses are
driven through `check_implication_results` in
`tests/test_public_claim_surface.py`. The carrier and checker remain
evidence/projection-only (`authorizes_mutation=False` and
`replay_authorized=False`); this does not freeze a schema, establish a public
claim, or create AF3--AF6 authority.

**Implication adversarial hardening (2026-08-11):** The PC3 checker now
re-derives every supplied context-projection root from its typed body before
matching it to an edge; a tampered stored root emits
`PUBLIC_CLAIM.CONTEXT_PROJECTION_ROOT_MISMATCH` and cannot establish a
positive result. Positive edges also require an exact edge-body match in the
manifest-bound `PublicClaimImplicationRegistry`; an arbitrary caller rule id
emits `PUBLIC_CLAIM.IMPLICATION_RULE_UNREGISTERED`, while an omitted or
tampered registry remains a typed blocker. Production-path tamper and
unregistered-rule witnesses are in `tests/test_public_claim_surface.py`.
This remains read-only evidence and does not create authority or a schema
freeze.

The implication graph and result checker now also reject subclass/lookalike
manifest, edge, and evaluation carriers before dereferencing claim/context
roots. This closes a bounded typed-waist escape hatch without changing
implication semantics or authority; guard-liveness is pinned by
`tests/test_public_claim_surface.py::test_implication_checker_rejects_lookalike_manifest_edge_and_evaluation`.

# Public Claim Algebra — Integration and Delegation Plan

## 1. Decision

LawVM should add an evaluated public-claim layer beside the existing declared
claim surface. The candidate correctly identifies that public conclusions are
a context-bound vector of propositions with independent states and lifecycle,
not a single `valid` or `certified` bit.

The architectural relationship is:

```text
ClaimSurfaceManifest
  = which public claims LawVM declares and what accounting they require

PublicClaimEvaluation
  = what exact checker/evaluator established for one exact context and policy

PublicClaimLifecycle
  = append-only withdrawal, supersession, taint, restoration, and current view
```

These must be linked through an explicit declaration-to-rule crosswalk, not
collapsed into one mutable registry. Public claim results are evidence/
projection objects and cannot authorize legal-state mutation.

## 2. Current owners and gaps

- `src/lawvm/core/claim_surface_manifest.py`: declared subset of public claims,
  required objects/roots, non-guarantees, checker level, and manifest root;
- `src/lawvm/core/invariant_spec.py` and `invariant_generator.py`: invariant
  coverage and live-accounting obligations for declared claims;
- `src/lawvm/core/claim_assumption_binding.py`: claim/non-guarantee binding;
- `src/lawvm/substrate/checker.py`: integrity, certification, totality, and local
  compatibility top-line results;
- `tests/fixtures/certificate_checker_model/`: independent transition and
  certificate-envelope checker models retained as test evidence; no maintained
  production envelope/L3 admission consumer exists;
- `src/lawvm/substrate/totality.py` and `corpus_totality.py`: bounded totality
  evidence, currently not a positive claim owner without an independently
  verified universe/trust anchor;
- `src/lawvm/substrate/signature_attestation.py`: detached attestation
  schema/projection only; cryptographic verification and trust-policy
  acceptance remain unsupported until a real owner exists;
- `src/lawvm/core/manual_claims/`: useful append-only/manual lifecycle precedent,
  but not a public proof-result owner;
- `notes/PUBLIC_SCHEMA_PLANE_REGISTRY.md`: required plane, authority, rebuild,
  compatibility, and consumer policies for any public schema.

The missing owner is a typed, machine-derived, exact-context public claim result
and lifecycle evaluator. Its module/package placement is deliberately not
frozen by this plan; the plane/consumer audit in PC0 decides it.

## 3. Adopt, adapt, bank, reject

| Candidate design | Disposition | LawVM interpretation |
|---|---|---|
| Exact content-addressed claim context | Adopt | Bind exact subject, roots, jurisdiction/work, branch, scope, time/account/source/status/policy/checker heads needed by that claim. |
| Atomic proposition results | Adopt | One evaluator contract per proposition; results from another context/evaluator cannot be reused implicitly. |
| Evaluator/composite result algebra | Adopt | Preserve `established`, `qualified`, `refuted`, `blocked`, `contradicted`, `uncheckable`, `unsupported`, `invalid`, and `not_computed` as evaluator/composite verdicts. |
| Result lifecycle algebra | Adopt | Keep `active`, `withdrawn`, `tainted`, and `superseded` in a separate append-only lifecycle carrier; lifecycle never changes historical evaluator truth or result identity. |
| Vector of public claim kinds | Adopt principle | No universal top-line; exact registered rule per claim. |
| Required versus disclosure axes | Adopt | A claim can be established while a disclosed stronger axis is not computed, if its wording/non-guarantees say so. |
| Append-only lifecycle | Adopt | Current result is a query over immutable result/status events. |
| Signatures do not promote truth | Adopt | Cryptographic validity and trust acceptance are separate atoms; neither proves source meaning. |
| Claim-specific public wording | Adopt | Wording names exact subject/scope/policy and non-guarantees. |
| Candidate fixed atom and claim catalogs | Adapt/bank | Seed only atoms with current production proof owners; others remain unsupported/not-computed. |
| Candidate hash domains/schema v1 | Bank | No public freeze before owner decision, crosswalk, independent implementation, and real consumers. |
| Clean-room evaluator in production | Reject | It duplicates canonical roots and validates its own scaffold. |
| Checker top-line mapped to public truth | Reject | Existing top-line enums remain local compatibility summaries. |
| Claim result or manual acceptance grants replay | Reject | Cross-plane authority promotion is forbidden. |
| Generic public `VALID`, `OFFICIAL`, `FINAL`, `CORRECT`, or `COMPLETE` badge | Reject | Only exact proposition wording under its context is allowed. |

## 4. Semantic decisions before implementation

### 4.1 Declaration/result identity relationship

The current `ClaimSpec` identity commits public wording. Candidate result
identity excludes display wording. Preserve both facts: declaration identity
continues to identify the public statement; result identity identifies machine
assessment under an exact rule/context/evaluator. Add a versioned crosswalk
rather than changing the existing manifest hash.

### 4.2 Context minimality and exactness

Each claim rule names required context fields. A universal mega-context would
make unrelated changes invalidate every result; an under-bound context permits
proof reuse across different subjects/states. For every binding classify it as
required identity, disclosed witness, or irrelevant-with-proof.

### 4.3 Evaluator authority

An atomic result is accepted only when produced by the registered evaluator
contract and recomputable from pinned inputs. Caller-authored `established`,
confidence, certified, selected, signature, or official-source fields are inert.

### 4.4 Result precedence and contradiction

Multiple current accepted results for the same proposition/context/evaluator
must be identical or explicitly contradictory. Event/list order cannot select
one. Withdrawal and supersession are append-only status facts, not mutation of
the old result.

### 4.5 Implication graph

Implications are registered, acyclic, exact-context rules. Stronger claims may
imply narrower claims only through explicit context projection verified by the
checker. No implication edge targets replay authority. A process-local admission
proof may be reported as one atomic fact and consumed only by its phase-local
owner; the public result never grants or implies mutation permission.

## 5. Work stages

### PC0 — Claim/evaluator/consumer census and owner decision

Inventory:

- every current `ClaimSpec` and public sentence;
- invariant/accounting paths backing it;
- checker, certificate, selection, totality, transition, signature, source,
  authority, and projection result types;
- public/viewer/API labels and top-line compatibility enums;
- manual claim lifecycle consumers;
- every schema/claim root and persisted artifact.

Produce one table per candidate atom: exact production evaluator, context,
inputs, output mapping, independence statement, missing-proof state, and public
wording impact. Mark atoms with no owner `unsupported` or `not_computed`.

Block PC7 until the typed `PublicSchemaDescriptor` registry (plane, authority,
coverage, rebuild, import, compatibility, and consumers) has a named owner and
live descriptor tests. Adjudicate whether evaluated public claims live with core declarations, the
substrate checker, or a narrow package spanning them through typed adapters.
Do not implement before one canonical owner is chosen.

### PC1 — Internal context, atomic result, and rule carriers

Implement private/non-frozen carriers with exact runtime types, closed enums,
canonical JSON via existing substrate functions, and no dynamic semantic shape.
Add:

- context binding validation;
- evaluator-contract identity and acceptance;
- atomic result with evidence/proof ids and disclosure axes;
- claim rule with required atoms, implications, wording template, and explicit
  non-guarantees;
- a typed `PublicClaimEvaluationReport` containing an ordered tuple of result
  rows/rejections and a committed report root, never a semantic `dict`.
- a `PublicClaimPolicy`/rule-root binding for evaluator identity and trust
  anchors; caller-carried `established`, confidence, or status fields are inert.

Add no authority/finality atoms lacking production proof owners.

### PC2 — Low-risk checker adapters

Start only with propositions already independently owned, such as:

- artifact/envelope integrity;
- source bytes availability versus digest-only/missing;
- source manifestation identity/root equality;
- transition trace fold verification where currently supported;
- exact finite-selection verification after FS5;
- residual-policy verification;
- bounded within-work/corpus totality only where a checker-owned committed
  universe and trust anchor exist; otherwise emit `not_computed`;
- source manifestation identity/root equality through `substrate/source.py`,
  source-witness sets, and the source-correction plan's source-account adapter;
- projection derivation only for registered, independently re-derived families.
- real replay-dossier prerequisite evidence through the CNF dossier owner;
  missing selected-state, identity/occupancy, context, or account-head owners
  maps to a context-bound `blocked` dependency, while a dossier-only positive
  remains `not_computed` until the independent CNF checker is bound.

The adapter maps typed results, never checker message text or the local top-line.
Missing evaluator/run is `not_computed`; missing bytes is `uncheckable`; unknown
rule is `unsupported`; malformed/forged input is `invalid`; a proved false
proposition is `refuted`.

### PC3 — Composite evaluation and implication

Evaluate a small initial claim subset already declared in
`ClaimSurfaceManifest`. Require exact context, policy, all required atoms, and
disclosure rendering. Prove that unrelated atoms do not change the result and
that stronger-to-weaker implication requires a registered context projection.

No universal success result is emitted. The output is the typed
`PublicClaimEvaluationReport` whose rows bind each registered claim id to an
exact result/rejection. The FI replay-dossier guard test drives this blocker
through `evaluate_claim`; a wrong dossier root is invalid rather than filled
from registry or replay-product metadata.

### PC4 — Append-only lifecycle and current view

Define immutable result registration and status events for withdrawal,
supersession, taint, and restoration. Each event has an intrinsic event id,
dense sequence, exact result binding, status-head root, and permutation-
invariant derivation. Dependency invalidation is a typed derived issue/status
reason unless a separate event vocabulary is deliberately ratified. Derive
current status at query time from exact heads. Reuse lessons from `manual_claims`
storage, but do not copy confidence/review acceptance into evaluator semantics.

Preserve earlier public/evidence rows and explain why the current result changed.
Source corrections and retractions feed dependency status through typed ids.

### PC5 — Public wording and projection migration

Build a projection from machine result plus declaration wording/non-guarantees.
Every output states subject, scope, time/account/source horizon, profile/policy,
checker contract, result state, disclosed uncomputed axes, and non-guarantees.

Migrate viewer/report/API labels only after production-path tests prove that
forbidden generic labels cannot reappear through fallbacks, translations, or
compatibility top-lines. Projections are rebuildable from committed results.

### PC6 — Transition, authority, commitment, and reliance atoms

These stay `not_computed`/`unsupported` until the canonical-operation and
authority/finality plans provide independently checked production objects.

Then add distinct atoms for:

- transition account validation;
- independent actual-account reconstruction;
- process-local execution admission at a named instant;
- exact expected/actual reconciliation;
- atomic namespace history commitment;
- fresh current status and policy eligibility.

Historical commitment remains distinct from current reliance. Neither public
claim result is a reusable capability.

### PC7 — Schema/public freeze

Freeze only after independent implementation reproduces vectors; FI plus a
materially different frontend exercise clean, qualified, blocked, refuted,
uncheckable, invalid, withdrawn, and superseded paths; lifecycle persistence
and projection rebuilding hold; consumer migration is documented; and owner
ratifies exact public wording and non-guarantees.

## 6. Scaffold controls

| Scaffold | Stop | Bank | Parity/replacement | Delete |
|---|---|---|---|---|
| Candidate reference evaluator | Needs a second claim ontology or begins deciding missing production atoms | Retain vectors and adversarial cases | Production evaluator reproduces admitted context/result/lifecycle cases | No active production import; retain independent fixtures only |
| Checker-to-claim adapter | Reads message text/top-line or invents source/authority meaning | Atom remains `not_computed`/`unsupported` | Exact typed-result mapping and mutation tests pass | Delete only if a direct registered evaluator contract replaces it; otherwise ratify it as the maintained seam |
| Public wording bridge | Human wording starts affecting semantic identity/result | Keep legacy label as explicitly bounded compatibility projection | New projection holds across CLI/API/viewer/locales and schema versions | Remove generic badges/fallback labels only after external API/viewer consumers migrate |
| Manual lifecycle bridge | Confidence/review acceptance affects machine verdict | Keep manual events as overlay | Exact typed crosswalk proves separation | Delete bridge when public lifecycle has its own owner |

## 7. Delegation map

All lanes pin the same exact base commit. Independent lanes use separate
worktrees; schema, checker-root, and consumer migrations merge serially.

| Lane | Owned region | Forbidden region | Deliverable |
|---|---|---|---|
| PC-A inventory/adjudication | claim/invariant/evaluator/consumer census and decision record | production writes | exact atom-owner and declaration/result crosswalk |
| PC-B result algebra | owner-ratified internal context/result/rule module | checker internals, replay, manual confidence | typed private evaluation carriers |
| PC-C checker adapters | substrate checker/trace/certificate adapter layer | mutation, source parsing, public wording | exact low-risk atomic results |
| PC-D lifecycle | append-only result/status persistence and dependency query | changing old result identity and manual claim semantics | current-view derivation |
| PC-E projections | CLI/API/viewer wording and rebuildable output | checker control flow and legal state | proposition-specific public surface |
| PC-F frontend qualification | FI and second-frontend claim dossiers | shared claim schema/authority owners | real context/result/lifecycle evidence |
| PC-R adversarial review | read-only integrated diff and public wording attacks | writes | overclaim, implication, and authority audit |

Shared claim declarations, schema registry, checker roots, and CLI/viewer
inventory files merge serially. A lane stops rather than extending another
lane's semantic owner.

## 8. Test and evidence matrix

Required coverage includes:

1. every atomic and composite result state and all meaningful orthogonality
   pairs;
2. wrong subject/root/branch/scope/time/account/source/status/policy/checker
   context rejection;
3. absent evaluator/run versus missing bytes versus proved false versus malformed
   input distinctions;
4. duplicate/conflicting current results independent of event order;
5. withdrawal, supersession, taint, restoration, and dependency invalidation
   without erasing history;
6. integrity/signature/trust/officialness cannot promote source meaning,
   compiled state, authority, finality, or reliance;
7. checker top-line and manual confidence cannot feed public verdicts;
8. exact finite-selection and totality denominators, including shortfall/surplus;
9. historical commitment remains recorded after reliance becomes stale/refuted;
10. production-path wording fire drills through CLI, API, viewer, locale, and
    fallback error paths;
11. no-leak tests proving claim result/status never reaches replay admission,
    `LegalOperation`, `IRNode`, timeline selection, or mutation control;
12. one real FI work and one heterogeneous frontend before any freeze;
13. projection deletion/rebuild and unknown-load-bearing-field rejection;
14. permutation/hash-seed and mutated-root tests;
15. evaluator policy/trust-root mismatch; declaration manifest root remains
    unchanged when result status changes;
16. result identity is independent of display phrase; status-event sequence,
    head-root replay, replacement binding, and reorder rejection hold;
17. current totality remains `not_computed` without checker-owned proof;
18. schema-descriptor missing/duplicate/plane-authority violations and typed
    report-carrier checks fire;
19. dependency invalidation is a derived status/finding, not an implicit
    lifecycle authority event.
20. AF0--AF2 verifier reports cross the public atom adapter only with exact
    subject/account/input-root bindings; intact model-only reports remain
    `blocked`, while stale report or context roots are `invalid`, including a
    forged empty-residual `verified`-shaped report.

## 9. Cross-plan dependencies and escalation

Public claims consume, but never own:

- source identity/correction/currentness from the source plan;
- canonical operation/transition account verification from the operation plan;
- exact selection verification from the finite-selection plan;
- admission/history/reliance proofs from the authority/finality plan;
- profile-bound CNF equality only after CNF qualification.

Owner adjudication is required for module/plane ownership, declaration/result
identity, initial public claim catalog, context bindings, implication rules,
wording/non-guarantees, persistence schema, and public freeze. Any proposal to
publish execution/finality/current-reliance claims without their production
proof owners stops and escalates.

## 10. Definition of done

The public claim algebra is integrated when declared claims and evaluated
results have one explicit crosswalk; each active atom has one exact evaluator
contract; missing proof remains visible; results and lifecycle are append-only,
context-bound, and independently reproducible; implications are explicit and
acyclic; projections use proposition-specific wording; FI and a second frontend
hold; public schemas are registered and rebuildable; and no result, status,
signature, confidence, or top-line summary can authorize replay or masquerade as
unbounded legal/source truth.
