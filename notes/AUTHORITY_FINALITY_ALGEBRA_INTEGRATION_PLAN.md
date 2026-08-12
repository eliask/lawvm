> **Status (2026-08-11):** AF0--AF2 shadow containment only; AF3--AF6
> explicitly blocked pending owner-ratified independent account reconstruction
> and a real crash-safe namespace store. The AF2 verifier now emits separately
> typed blockers for proposal/subject/before-state binding, neutral-account
> ownership, source-head/currentness ownership, qualification coverage, and
> policy-owner acceptance. A first local SQLite experiment was
> adversarially rejected and removed; it must not be treated as an AF3--AF6
> implementation or as qualification evidence.
> **Execution overlay:**
> `SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md` §§2, 4, 13, 17 is the
> controlling AF gate. AF3--AF6 remain absent; a future generic source/claim
> event store does not satisfy the authority prerequisites or authorize an AF
> namespace implementation.
> **Planning basis:** committed LawVM head `076cc4cd1`; candidate patch
> SHA-256 `d65cdc439f258e0200067af1d5acbf56ee661f82055dd1eb016c5ed53847b1b6`,
> designed against `3423de5d7`. Nothing in the candidate or this plan grants
> mutation authority, namespace finality, legal finality, or current reliance.
> **Source artifact:**
> `.tmp/authority_finality_algebra/lawvm_authority_finality_algebra_v1.patch`.

**AF2 cached-account-root guard (2026-08-11):** The model-only verifier now
retains distinct blocking residuals when an expected account's cached universe
root or any cached leaf root is stale, in addition to the aggregate account
root check.  This is an evidence-integrity ratchet only; it does not ratify
the account grammar, bind an independent observation owner, or relax the
AF3--AF6 stop boundary.  Guard-liveness is pinned by
`tests/test_authority_verifier_foundation.py::test_expected_account_cached_leaf_and_universe_roots_are_checked`.

**Public-claim crosswalk evidence (2026-08-11):** The AF2
`IndependentVerificationReport` is now consumed by exactly one typed public
adapter, `evaluate_authority_verification_fact`, under the
`INDEPENDENT_RECONSTRUCTION_VERIFIED` atom.  The adapter requires exact
`subject_root`, `transition_account_root`, and `transition_trace_root`
bindings, verifies the committed report root, and exposes residual/status
codes without consuming message text or the non-granting authorization
projection.  Every intact AF2 report maps to public `BLOCKED`; an empty-
residual report that derives `VERIFIED` still maps to `BLOCKED`, and stale
report/context roots map to `INVALID`.  The production path and adversarial
witnesses are in `tests/test_public_claim_evaluation.py`.  This closes an
AF0/AF2-to-PC2/PC6 evidence seam only: it does not establish an independent
account owner, active admission, mutation authority, durable history, finality,
current reliance, public schema, or AF3--AF6 prerequisite.

**AF2 policy-shape qualification (2026-08-11):** The model now exposes the
observation-only `AuthorityPolicyQualification` seam.  It checks the exact
checker-owned protocol set, verifier membership, policy-root freshness, and
closed tuple shape before `assess_verification` consumes the policy.  A
structurally valid result remains distinct from policy acceptance: the
assessment still emits `POLICY_OWNER_UNBOUND`, carries the qualification root,
and never reaches apply as authority.  A broadened protocol set, untrusted
verifier, or stale policy root is retained as a typed
`POLICY_CONTRACT_UNQUALIFIED` blocker on the production assessment path.
This qualifies only the AF2 policy contract; it does not bind a deployment
owner or verifier registry, alter account grammar, or relax the AF3--AF6 stop
boundary.  Guard-liveness and mutation witnesses are in
`tests/test_authority_verifier_foundation.py`.

# Authority and Finality — Integration and Delegation Plan

## 1. Decision and reliance boundary

LawVM should adopt the candidate's proposition separation and adversarial state
machine as the target for a future local trusted kernel:

```text
portable transition proposal
  != accepted independent reconstruction
  != accepted execution grant
  != fresh process-local authorization to attempt
  != namespace-local historical commitment
  != current policy-scoped reliance eligibility
```

LawVM should not add the candidate's parallel grants, leases, transition
accounts, status service, or finality schemas now. Current containment is
deliberate: legacy permits are inert, the minter is rejection-only, transition
accounts remain draft/RC, and exact-head admission is FI-pilot-local.

This plan therefore begins by finishing neutral transition accounting and an
independent verifier. Only then may an owner-ratified process-local capability
and durable commit mechanism be considered.

## 2. Current owners and intentional absences

- `src/lawvm/core/promotion_chain_carriers/dossier.py`: rooted promotion
  evidence and exact binding checks;
- `candidate.py`, `candidate_set.py`, `execution_subject.py`, and
  `evidence.py`: candidate, materiality, dry-run, assessment, and adjudication
  carriers;
- `permit.py`: byte-preserved legacy permit whose runtime mutation authority is
  permanently false;
- `mint.py`: rejection-only minter, currently terminating at
  `VERIFIER_ABSENT`;
- `transition_account.py`, `transition_account_validation.py`, and
  `transition_account_reconstruction.py`: draft expected account, fail-closed
  validation, and RC comparison. The current reconstruction module compares
  already-decoded values and is not independent proof;
- `src/lawvm/core/execution_authorization.py`: non-granting authorization
  assessment/evidence carrier;
- `src/lawvm/core/apply_seam.py`: exact-state phase-local admission request and
  `PhaseLocalAdmissionDecision`/`PhaseLocalAdmissionMode` decision boundary;
- `src/lawvm/finland/pilot_execution_admission.py`: FI-local exact-head attempt,
  head swap, and bounded publication evidence;
- `src/lawvm/substrate/checker.py`: offline, non-mutating integrity and
  certification checks.

There is no shared durable namespace-head/history/commit owner, accepted
independent execution verifier, portable execution grant, or current-reliance
status service. Absence is not an invitation for a lane to mint one locally.
The future trusted-kernel reservation/lease owner must explicitly reuse or
supersede the existing phase-local admission seam; it must not create a second
apply authority boundary.

## 3. Adopt, adapt, bank, reject

| Candidate design | Disposition | LawVM interpretation |
|---|---|---|
| Six distinct propositions | Adopt | Encode non-implications in specs, types, and production guard-liveness tests. |
| Portable proposal is inert | Adopt | Crosswalk from the existing promotion dossier/execution subject; proposal bytes never grant. |
| Independent reconstruction acceptance | Adapt | First establish a genuinely independent account verifier; current RC equality is insufficient. |
| Exact-subject/head/generation reservation | Adopt later | Trusted-kernel, process-local object only after verifier and store owner exist. |
| Three freshness checks | Adopt later | At reservation, before first provisional write, and at commit linearization. |
| ABA-safe namespace generation | Adopt later | State hash equality alone never restores a stale reservation. |
| Provisional isolation | Adopt | No canonical head/history changes before reconciliation and commit. |
| Exact expected/actual account equality | Adapt | Define the neutral account's closed exclusions first; no vague semantic quotient. |
| Atomic head/history/consumption/release | Adopt only with real store | A Python world-state simulation is not durability evidence. |
| Historical finality versus current reliance | Adopt vocabulary | Always qualify as LawVM-namespace history and named-policy reliance. |
| Local and federated profiles | Bank federated | Build no delegation/anti-equivocation machinery without a deployment need. |
| Candidate `ExecutionGrant` and `ExecutionLease` types | Reject now | They would duplicate current containment and imply authority before an owner exists. |
| Caller-provided actual account root | Reject | Actual account must be reconstructed from independently owned observations. |
| Serializable/bearer capability | Reject | Phase-local admission cannot be replayed from portable bytes. |
| Legal, official, judicial, or promulgation finality | Reject | Outside LawVM's namespace claim. |

## 4. Decisions requiring owner ratification

### 4.1 Trusted-kernel boundary

Decide which process owns reservation, first-write admission, provisional
isolation, reconciliation, and commit. An ordinary dataclass, content-addressed
record, truthy field, or caller token is not a capability boundary.

### 4.2 Independent verifier

Define independence claim-relatively. The verifier may consume canonical
operation materiality, before state, independently observed writes, receipts,
mutation-boundary proofs, migrations, findings, residuals, and coverage. It may
not trust the producer's account root or call the same replay function and call
the result independent.

### 4.3 Neutral transition account

Ratify its categories, exclusions, identity, ordering, and cross-category
constraints. If run-local metadata is excluded, the exclusion set must be
closed and tested. Draft/RC roots cannot be silently reinterpreted as the new
account.

### 4.4 Durable atomicity

Choose the state-store/CAS/history owner and crash-recovery contract. Atomicity
means no observable state where only some of head advance, history append,
reservation release, or any grant consumption occurred.

### 4.5 Grant model

For a local single-writer deployment, owner policy may be evaluated inside the
trusted kernel without creating a portable bearer grant. Authenticated portable
grants, revocation serials, delegation, and anti-equivocation are a separate
federated design and remain banked.

## 5. Work stages

### AF0 — Containment inventory and proposition crosswalk

Map every current dossier, assessment, dry-run, legacy permit, account, FI
admission receipt, head-swap receipt, checker result, and publication record to
the six propositions. Record `no current owner` rather than inventing one.
Include `ExecutionAuthorization`, `PhaseLocalAdmissionMode`, certificate/
permit quarantine, current minter, strict-apply, and existing containment tests
in this inventory. A selection or verifier result must not reach apply through
an assessment path unnoticed.

Add/strengthen ratchets proving:

- legacy permits never authorize regardless of their serialized status;
- a complete dossier still stops at `VERIFIER_ABSENT`;
- a landed write, matching oracle, trusted source, signature, or selection proof
  cannot mint authority;
- FI pilot evidence is not portable admission, history inclusion, finality, or
  reliance.

No new public carrier lands here.

### AF1 — Admission qualification of the neutral transition account

Dependency and primary seam: the canonical-operation plan's neutral account and
independent checker, projected through existing transition-account modules.
This stage does not redefine account leaves, roots, operation meaning, receipts,
or mutation proofs. Gaps return to CO4/CO7 and remain unsupported here.

Work over each account family already qualified by its owner:

1. bind the exact proposal, execution subject, before-state, account schema, and
   accepted checker contract;
2. require independently reconstructed expected and actual accounts from
   primitive observations; the caller cannot supply an actual root;
3. reject missing, duplicated, category-crossed, unowned, schema-mismatched, or
   context-reused leaves/results;
4. prove exact accepted equality without consulting a caller-authored match bit;
5. retain every unsupported operation/account category as a typed result;
6. publish an admission-readiness matrix without creating mutation authority.

First qualified subjects: exact single-node replace, insert, repeal, declared
no-op/tombstone, and one ordered multi-member failure. Migration/relabel follows
only after lineage leaves close.

Stop if the account needs a generic ontology or another scaffold mainly to test
itself. Bank unsupported categories instead.

The canonical-operation plan owns account leaf grammar, roots, and operation
meaning. AF1 owns only exact-context admission qualification. Actual observations
must identify their sources (write receipts, observed-write audit, mutation
accounting/events, migrations, findings, residuals, and coverage) and prove
closed leaf ownership. Qualified no-op/tombstone categories need witnesses;
they are not assumed legal facts.

### AF2 — Independent verifier and acceptance

Primary seam: a checker/verifier boundary separate from replay and permit mint.

The verifier recomputes exact proposal and account roots, checks subject/state,
validates proof/coverage closure, and emits a non-authorizing verification
result. A separately owned acceptance policy decides whether that verifier and
contract are accepted for this local kernel.

`mint.py` remains rejection-only until this stage survives adversarial review
and explicit owner approval. Keep these carriers distinct:

```text
independent verifier result
  -> acceptance-policy assessment
  -> non-granting ExecutionAuthorization evidence
  -> PhaseLocalAdmissionDecision at exact subject/state
  -> future kernel-internal reservation (if ever ratified)
```

No generic `valid`, `verified`, or `accepted` boolean controls replay, and
verification acceptance still does not authorize a write.

### AF3 — Process-local reservation and first-write admission

Primary seam: a newly ratified trusted-kernel/state-head owner, initially local
and bounded.

Reservation binds exact:

- proposal/account roots;
- execution subject;
- namespace head, generation, parent, and before-state root;
- accepted verification and policy decision;
- current dependency/status heads;
- transaction identity and expiry;
- exclusive reservation record.

The consumed object is a kernel-internal reservation record identified by an
exact transaction/reservation id and state-store CAS generation; it is not an
`ExecutionAuthorization`, a portable decision, or a caller-supplied account
root. The resulting lease is kernel-created, unencodable, non-content-addressed,
transaction-bound, and unusable outside the reservation owner. The kernel
rechecks every field immediately before the first provisional write.

### AF4 — Provisional execution and reconciliation

Execute outside canonical namespace state. Independently capture actual
receipts/audits/account. Recheck status/dependencies at every boundary. Exact
account mismatch, crash, abort, expiry, or revocation produces a conserved
rejection/mismatch record and cannot advance canonical state.

No post-write success can retroactively authorize an attempt that was not
authorized before its first write.

### AF5 — Durable atomic commit

Implement only against a real store with compare-and-swap and crash recovery.
At the linearization point recheck subject, head/generation, verification,
policy, dependencies, reservation, and expected/actual equality. Then atomically
install the successor head, append the history commit, consume the exact
kernel-internal reservation record, and release reservation. No assessment or
portable result is consumed.

Test every crash/interleaving boundary. A partial commit is a blocker, not an
eventually consistent success.

### AF6 — Namespace history and current reliance

Define namespace-local historical commitment as a monotone history fact. Build
current reliance as a separate query over current head, status head, policy,
dependencies, and freshness. Later taint or retraction changes reliance without
erasing historical evidence.

This stage is blocked/deferred until AF5 supplies a real state-store and crash-
recovery owner. No production namespace-history schema or public finality/
reliance claim may be created from the reference `World` simulation.

Public wording always names namespace, policy, subject, time, and non-guarantees.

### AF7 — Optional federated profile

Begin only after AF5, an actual multi-operator need, authenticated grant and
revocation protocols, unique serials, anti-equivocation policy, and owner review.
It is not required for ordinary local compilation.

## 6. Scaffold controls

| Scaffold | Stop trigger | Bank trigger | Replacement/parity trigger | Deletion trigger |
|---|---|---|---|---|
| Candidate state-machine oracle | It starts modeling production via generic dynamic objects or invents authority | Keep transition traces and attack cases | Real account/admission/store paths reproduce accepted and rejected traces | Remove any active adapter; retain independent fixtures only |
| Account RC adapter | It cannot reconstruct from independent primitive inputs | Unsupported categories remain typed RC residuals | Exact leaf/root parity for the qualified matrix | Delete after neutral account owner consumes the same fixtures |
| FI local admission bridge | It would become a portable/shared permit by convenience | Keep FI pilot evidence local | Second heterogeneous subject and trusted-kernel contract pass | Retire only after shared local kernel preserves exact semantics |
| Legacy permit compatibility | A consumer tries to treat it as authority | Preserve historical decode/rejection | New consumers reject it recursively | Retain decoder as long as old artifacts exist; never reinterpret |

## 7. Delegation map

All implementation lanes use separate worktrees on an exact pinned base.
Authority-bearing carrier edits and FI apply/admission edits have one writer
and merge serially.

| Lane | Owned region | Forbidden region | Deliverable |
|---|---|---|---|
| AF-A containment/adjudication | authority specs, carrier/consumer inventory, ratchet tests | authority creation | proposition map and unresolved-owner register |
| AF-B account qualification | admission adapters and exact-context account tests | account grammar/roots, grants, leases, publication, parser semantics | accepted-family readiness matrix and context-reuse attacks |
| AF-C verifier | checker-local verification/acceptance seam | mutation and state-head ownership | non-authorizing exact verifier result |
| AF-D FI qualification | bounded FI pilot adapter and real fixtures | shared portable authority and schema freeze | heterogeneous account/admission evidence |
| AF-E trusted kernel/store | future reservation/head/history/CAS module after approval | source interpretation, public legal claims | race/crash-safe local commit path |
| AF-F public reliance projection | history/status/reliance query and wording | mutation authority and history rewriting | policy-scoped current result |
| AF-R adversarial review | read-only integrated diff and attack traces | writes | repeated reliance-safety verdict to convergence |

## 8. Test and evidence matrix

Required tests include:

1. forged `valid`, `verified`, `authorized`, `official`, confidence, signature,
   and replay-authorized fields remain inert;
2. complete dossier and matching dry run remain non-authorizing without the
   accepted verifier and local admission boundary;
3. independently reconstructed account is required; self-comparison and copied
   roots are uncheckable;
4. wrong subject, stale head, generation ABA, dependency taint, revocation,
   expiry, duplicate reservation, status change, and concurrent head advance
   reject before first write;
5. provisional attempt cannot alter canonical head/history/consumption;
6. account mismatch cannot commit and remains an inert conserved record;
7. successful commit happens exactly once; retry/double-consumption rejects;
8. crash before, during, and after the linearization point recovers to one valid
   atomic state;
9. later taint preserves historical commit and invalidates fresh reliance;
10. production-path guard-liveness drives current minter, FI pilot, strict apply,
    account validation, verifier, and store boundaries;
11. no-leak tests prove no lease/capability reaches canonical JSON, packs,
    `LegalAddress`, timelines, public projections, logs, or exception payloads;
12. reference-`World` crash/race tests are marked model-only and cannot satisfy
    real-store qualification;
13. real FI cases plus a materially different frontend/operation category.
14. the public-claim adapter accepts only the exact AF2 report/context
    crosswalk, preserves every residual/status code as evidence, and cannot
    turn a model-only or forged `VERIFIED` shape into a public positive atom.

## 9. Cross-plan dependencies

- Canonical-operation integration owns occurrence/materiality and neutral
  transition semantics required by AF1.
- Finite selection may supply checked selection evidence; it never supplies
  authority by itself.
- Source correction supplies current dependency/source heads and retractions.
- Public claims may expose verification, namespace commitment, and reliance only
  after the corresponding AF stage is production-live.
- CNF/account equality is a projection/equivalence fact, never execution grant.

The authority dependency DAG is strict: AF-C verifier output is non-authorizing
input to AF-E; AF-E depends on AF1/AF2 and the existing apply seam; AF-F depends
on AF5/AF6. One writer owns `apply_seam.py`,
`execution_authorization.py`, and authority account adapters at a time.

## 10. Escalation and definition of done

Owner approval is required before creating any accepted verifier, process-local
lease, mutable namespace head, history commit, grant/status service, or public
finality/reliance schema. Durable schema freeze or federated authority is a
candidate for owner-mediated highest-regret review if ordinary adversarial
iteration cannot settle it.

Stop immediately if a lane proposes a portable bearer capability, caller-owned
actual account, post-write authorization, generic `valid` gate, same-state hash
as freshness, or legal/official finality wording.

The local authority/finality design is done only when there is one neutral
account owner, genuinely independent reconstruction, one explicit verifier and
acceptance boundary, a kernel-created unencodable admission capability, a real
crash-safe atomic store, separate historical and current-reliance queries,
conserved failures, two heterogeneous qualification subjects, live adversarial
guards, and no duplicate or portable authority path.
