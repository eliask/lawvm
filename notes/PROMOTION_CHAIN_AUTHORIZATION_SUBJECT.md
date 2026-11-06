# Promotion-chain subject, validation, and process-local admission

> **Status (2026-07-29):** Normative architecture and current migration
> contract. This replaces the superseded portable-`ExecutionPermit` target.
> `ExecutionAuthorization` is non-granting assessment/reporting evidence.
> `LegacyExecutionPermitV1` and its minter were retired and deleted
> (no production importer); no portable permit exists.
> No current serialized object is a mutation capability.
> This specification owns promotion evidence and exact process-local
> admission for that proposition. Its `PromotionDossier` is not the universal
> phase-result, account, checker-result, or seal carrier; those distinctions
> are owned by `LAWVM_SEMANTIC_SPINE.md` and its detailed
> `LAWVM_COMPUTATION_LIFECYCLE.md` subowner. Dependency closure and checked
> reuse are owned by `LAWVM_DEPENDENCY_CLOSURE.md`; neither grants admission.

## 1. The authority question

The constitutional chain is:

```text
source witness
  -> candidate claim
  -> non-granting assessment
  -> transition account and validation
  -> independently scoped reconstruction result
  -> dry-run proof
  -> agreement or adjudication
  -> process-local admission
  -> isolated transition + receipts
```

No intermediate evidence object grants permission merely by existing. A
candidate assessment occurs before execution and cannot prove the transition.
A dry run proves only its pinned runner, subject, and state. A landed write
cannot retroactively prove permission to attempt that write.

A reused computation is also an intermediate result. Even after its current
dependency closure and independent check pass, the exact attempted transition
must enter this process-local gate against the current state head.

The mutation boundary is therefore a process-local predicate, evaluated at the
transaction boundary:

```text
exact typed operation subject
+ exact current state/namespace head
+ pinned validation and policy results
+ required dry-run/adjudication evidence
-> ExecutionAdmission(accepted | rejected | unsupported | uncheckable)
```

Admission is not serialized authority. It is valid only for the exact subject,
head, profile, and transaction in which it is evaluated. If the head changes,
the prior result is invalid; a caller must begin a fresh attempt rather than
retrying under that result. A future deployment may require leases, issuance,
revocation, finality, or anti-equivocation, but those concepts are not part of
the current compiler contract.

## 2. Canonical chain

```text
SourceWitnessSet
  -> CandidateSet
  -> CandidateClaim
  + ResidualFact
  -> ResidualDisposition(non-granting, proof-linked)
  -> AuthorizationAssessment(non-granting)
  -> TransitionAccount(neutral content)
  -> TransitionAccountValidationResult
  -> ReconstructionVerificationResult
  -> DryRunTransitionProof(non-committing)
  -> AdjudicationDecision
  -> PromotionDossier
  -> ExecutionAdmission(process-local, exact-head)
  -> isolated replay / atomic head swap
  -> WriteReceipt + ObservedWriteAudit + ApplyOutcomeConsistency
  -> lineage/PIT products and scoped reliance-status evaluation
```

The account's semantic identity does not change when validation succeeds.
Validation and reconstruction are epistemic results over the same neutral
account root. `ApplyOutcomeConsistency` is post-apply evidence, not authority.
A local head-swap receipt proves one in-process reference change, not durable
publication, history, finality, or current reliance.

## 3. Typed objects

### 3.1 `SourceWitnessSet`

It binds:

- ordered source-unit identities and manifestation/bundle roots;
- source roles, acquisition lanes, exact spans/loci, and source profile;
- typed missing/pathology rows;
- a stable content-derived identity.

Missing units stay in the account as residuals. Discovery order is not source
identity.

### 3.2 `CandidateSet`

It binds:

- construction family, declared population, and scope;
- every candidate and every rejected/residual candidate;
- the claimed completeness dimension and evidence for it;
- generator/parser identity and configuration.

`complete` is never an unqualified claim about all legal interpretations.
Completeness is always relative to the named population, such as
`compiler_emitted_interpretations`.

### 3.3 `CandidateClaim`

It binds:

- the source-witness and candidate-set roots;
- canonical action, exact typed target, and target-region commitment;
- payload materiality, including explicit no-payload/tombstone semantics;
- temporal, extent, branch, and authority-regime commitments;
- declared migration/recovery/editorial-projection paths;
- parser/elaborator/lowerer lineage;
- every residual and forbidden shortcut.

Two otherwise text-equal claims differ when action, target, time, branch,
payload semantics, or expected mutation paths differ.

`CandidateRecord` owns the normalized operation materiality. A claim retains
that existing value plus its source/set binding, lineage, residual and shortcut
evidence; materiality fields and commitments are read projections rather than
another independently supplied copy. The v1 canonical claim encoding remains
flattened and excludes the record's leaf hash. Receiving still validates the
live nested record and its cached derivations, and independently checks unique
accepted membership against the complete candidate set. A shared reference is
neither membership nor authority; a separate equal valid record remains
semantically equivalent. Transition capture reconstructs its own record and
effective-time scope from validated primitives.

### 3.4 `AuthorizationAssessment`

This non-granting carrier answers whether the exact claim may proceed to the
next proof stage under a named policy. Its statuses are:

```text
eligible_for_dry_run | blocked | unresolved
```

It binds satisfied, unsatisfied, and forbidden proof clauses, strict/permissive
dispositions, safe defaults, and the evidence root. It does not answer whether
committed replay may mutate state. Any `ExecutionAuthorization` compatibility
projection has the same non-granting meaning.

### 3.5 `TransitionAccount`

The account is neutral canonical transition content. It commits to the exact
execution subject, before/after state commitments, resolver evidence, receipts,
observed-write and mutation-boundary evidence, migration/no-op lanes, findings,
residuals, and total population accounting required by its profile.

The current implementation is private RC0, not a frozen public schema.
Frontend-local legal denotation may produce account primitives, but shared
validation semantics belong in core once cross-frontend shape is proven.

### 3.6 `TransitionAccountValidationResult`

This is a total result over one unchanged account identity:

```text
verified | rejected | unsupported | uncheckable
```

The result binds the account root, validation profile, typed issues, and
retained check inputs needed by the next proof seam. A producer-authored status
does not substitute for recomputation by the validator.

### 3.7 `ReconstructionVerificationResult`

This result states whether an account was reconstructed from the canonical
primitive representation under a pinned reconstruction profile:

```text
verified | rejected | unsupported | uncheckable
```

A `verified` result retains or commits to the exact primitive bytes, validation
result, proposed and reconstructed roots, and verifier protocol needed to
recompute the claim. Account equality alone is not independent reconstruction.
The verifier does not re-interpret raw legal prose after a typed parser owns it.

The current FI RC0 verifies one exact `2000/1021` singleton all-write profile.
It is production-used and non-authorizing, but remains FI-local pending
heterogeneous qualification.

### 3.8 `DryRunTransitionProof`

The architectural target shape binds:

- exact claim, assessment, account, validation, and reconstruction results;
- pinned before state and isolated after state;
- resolver/selection evidence and expected receipts/migrations/findings;
- mutation-boundary, occupancy, conservation, and runner results;
- the declared temporal and branch selection evidence;
- `proved | failed | unresolved`.

A dry run executes the real transition semantics without publishing the after
state. Repeated runs are evidence only when their independence and retained
inputs are stated. A shadow scaffold proves only its declared seam.

The public `DryRunTransitionProof` now carries content-addressed roots and
statuses for the neutral transition account, its validator result, independent
reconstruction, and the typed context/selection/checkpoint proofs. It remains
an evidence projection: the producing FI verifier retains the live account and
reconstruction objects process-locally, while the core dossier checks exact
root/claim/assessment links. A root is not treated as an independently
reconstructed object merely because it is present.

### 3.9 `AdjudicationDecision`

This classifies the transition under a named policy. Closed statuses include:

```text
source_proof_sufficient
agreement_confirmed
oracle_suspect
manual_claim_validated
manual_frontier
non_commensurable
rejected
unresolved
```

The row binds the claim and dry-run proof, comparison manifestations,
adjudicator protocol where external, findings, and dependency/retraction
heads. Oracle equality is neither universally required nor allowed to rewrite
source-faithful replay.

### 3.10 `PromotionDossier`

The existing public `PromotionDossier` immutably aggregates the source witness
set, candidate set/claim, assessment, root-bound dry-run proof, adjudication
decision, residuals, findings, and dependency heads. It does not embed the
live account/validation/reconstruction objects or process-local admission; the
proof roots are joined to those objects by the producing verifier and exact-
head admission seam. FI production constructs this carrier-complete evidence
dossier for its exact singleton pilot, while the neutral dossier boundary
rejects stale or spliced downstream links.

The architectural target composition binds those existing carrier identities
to the account/check results without changing the account's semantic identity.
Missing links make the composition incomplete; they are not replaced with
defaults.

The dossier is evidence submitted to admission. It is not a permit and cannot
be consumed as a capability. It is also not a generic stage envelope or a
sealed artifact: its fields support this promotion claim only, and independent
checking and any seal remain separate objects.

### 3.11 `ExecutionAdmission`

Admission is evaluated immediately before mutation against:

- the exact operation/group subject and materiality commitment;
- the exact current state or namespace head;
- the required dossier/check results under the named policy;
- current occupancy, branch, temporal, and dependency conditions;
- the isolated transaction that will perform the attempt.

It returns an accepted, rejected, unsupported, or uncheckable process-local
result. Acceptance cannot survive an ABA/head change, be replayed for another
claim, or be serialized as future authority.

### 3.12 Transition and outcome evidence

The accepted transaction constructs the successor state in isolation. The
current exact FI profile can install that state into an isolated process-local
owner through one atomic local head change. The attempt emits:

- actual `WriteReceipt` rows;
- `ObservedWriteAudit`;
- mutation-boundary and conservation results;
- any operation-local migration/lineage events;
- `ApplyOutcomeConsistency`;
- a `LocalNamespaceHeadSwapReceipt`-meaning observation where applicable.

These objects prove what happened and whether it matched the admitted
transition. Timeline compilation and PIT materialization, when separately
performed, produce later evidence; the local head swap does not prove either.
None of these objects proves durable publication, finality, or reliance.

## 4. Residual fact and disposition

Residual fact and disposition are separate monotone records:

```text
ResidualFact
  residual_id
  code
  subject
  detail commitment
  origin

ResidualDisposition
  residual_id
  policy/profile root
  effect = blocks | qualifies | permits
  state = open | resolved | superseded
  resolving proof ids
  evaluated-at head/time when applicable
```

A later stage never closes a residual by omission or by rebuilding it with
`open=False`/`blocking=False`. It appends a proof-linked disposition for the
exact old residual and bounded dimension. The verifier derives control meaning
from the fact, disposition, pinned registry/policy, and current head; author
flags remain assertions, not control inputs.

Missing, surplus, duplicate-current, contradictory, stale-head, or unverified
dispositions block the affected claim. Supersession appends history; it never
erases the prior fact.

## 5. Atomic groups, conflicts, and temporal identity

- A source-atomic group has one ordered subject/account/admission. A member
  cannot execute through a singleton admission.
- Independent operations may be planned separately, but each admission binds
  the exact before-head sequence it consumes.
- Same-moment incompatible operations remain ambiguous until an explicit
  precedence/adjudication rule resolves them.
- Moves, renumbers, and destination collisions emit typed lineage evidence and
  are decided by the exact checked transition over source assignment and
  complete destination occupancy. PIT materialization only selects from the
  resulting assignment/history facts. A same-label rebirth proves no
  continuity by itself.
- Repeal and authorized no-op lanes are distinct; zero writes alone never
  proves a valid no-op.
- Branch and temporal selections are part of the subject. A proof for `actual`
  or one effective-time interpretation cannot gate another branch or time.

## 6. Current implementation boundary

Landed:

- content-addressed source/candidate/promotion carrier primitives;
- non-granting assessment and permanently non-authorizing legacy permit;
- neutral private transition-account RC0 plus process-local validation;
- FI-local primitive-byte reconstruction verification for the real pilot;
- exact-head process-local FI admission and one atomic local head swap;
- neutral dossier validation of assessment, dry-run, adjudication, and selected-
  claim content-address bindings (the live account/validation/reconstruction
  roots remain checked by the frontend admission seam);
- an evidence-only FI source-witness projection from the real staged archival
  amendment lane, threaded through the typed replay boundary and fail-closed
  for digest-only or unbound source corrections;
- actual receipts, observed-write, mutation-boundary, and outcome-consistency
  evidence;
- substrate L0 integrity and L1 finite-selection checking.

Not yet established:

- heterogeneous production qualification of the FI dossier/adjudication
  vertical beyond the exact singleton pilot (the singleton carrier-complete
  dossier and adjudication projection are landed; the broader declared
  denominator and remaining current-status seam are not);
- a portable/public transition-account schema or independent general verifier;
- durable replay history, publication, finality, or current reliance proof;
- complete source-to-operation or L2 transition checking in the substrate;
- heterogeneous end-to-end qualification for atomic group, repeal/no-op,
  migration, temporal, collision, and branch cases.

No current type may be described as supplying an item in the second list.

## 7. Migration and retirement

1. Keep `ExecutionAuthorization` as non-granting compatibility/reporting
   evidence; remove any control flow that treats its flags as permission.
2. `LegacyExecutionPermitV1`, its minter, and its rejection helper were
   retired and deleted (no production importer); any future strict consumer
   must reject the legacy schema. No strict consolidated-law consumer exists
   today.
3. Preserve the landed exact-singleton FI source, candidate, account,
   validation, reconstruction, admission, receipt, timeline, and adjudication
   composition; extend it to heterogeneous production cases without adding
   another carrier family.
4. Leave every missing link as a typed residual/incomplete dossier result.
5. Falsify the account/admission grammar on heterogeneous real or
   source-faithful cases before extracting a shared/public schema.
6. Replace FI pilot modules with thin frontend adapters once a qualified
   neutral owner consumes the real production seam; retain fixtures and
   independent regressions.

Do not introduce portable permits, leases, nonces, revocation, finality, or
reliance-status scaffolding without a concrete deployment threat model and an
independently reviewed authority protocol.

## 8. Required proof matrix

The production path is incomplete until tests establish:

- claim A's results cannot gate claim B;
- same op id with different target/action/payload/time/branch cannot collide;
- adding a candidate invalidates candidate-population-dependent results;
- missing source, account, proof, adjudication, or dependency remains visible;
- primitive/account/receipt mutation invalidates reconstruction or admission;
- profile, before-head, occupancy, branch, and temporal mismatch blocks before
  write;
- actual receipt/observed-write mismatch prevents process-local installation
  and any later publication claim;
- an atomic-group member cannot execute outside its group subject;
- a checked lineage relation preserves identity across a qualified migration;
  a same-label rebirth without that relation does not;
- authorized no-op is distinguished from absence of writes;
- projection, overlay, confidence, assessment, legacy permit, and post-write
  outcome flags cannot authorize;
- every nonpilot occurrence in the declared denominator has an explicit
  conservative lifecycle row;
- current reliance status, if emitted, is derived for a named head, policy,
  time, and dependency set rather than read from a serialized boolean.

## 9. Resolved questions and open frontier

Resolved:

- assessment before dry run is non-granting;
- account content and validation status are separate;
- reconstruction proof needs retained canonical inputs, not equal roots alone;
- mutation admission is phase-local and exact-head, not a portable capability;
- landed writes and local head swaps are evidence, not retroactive authority;
- oracle agreement is policy-dependent evidence;
- residual evidence is monotone; bounded RC0/checker-local lanes independently
  verify dispositions, while general positive clean/qualified activation
  remains open.

Open:

- heterogeneous dossier/adjudication qualification and the remaining
  current-status composition for the FI vertical (the exact singleton
  production dossier/adjudication projection is landed);
- the declared occurrence denominator beyond the singleton pilot source block;
- heterogeneous qualification and the boundary of shared account semantics;
- transactional/durable publication and reliance semantics, if the product
  later requires them;
- full independent source-to-transition checking and current reproducible
  release evidence.
