# Promotion-chain authorization subject and final replay permit

> **Status (2026-07-29):** Normative target design; implementation migration required.
> This resolves `LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md` G-EV-02 and D-CORE-01 at
> the architectural level. Existing `ExecutionAuthorization` remains a transitional reporting
> carrier until apply consumers migrate. Residual disposition follows the owner-ratified
> monotone model reconciled on 2026-07-17: producer-authored `open`/`blocking` fields are
> carried legacy assertions, never authority inputs.

## 1. The problem

The constitutional chain is:

```text
source witness
  -> candidate claim
  -> execution-authorization status
  -> dry-run/replay proof
  -> agreement or adjudication row
```

The middle link cannot be a final permission to mutate. If final authority exists before the
dry-run and adjudication links, those later links are decorative. If “replay proof” means committed
replay, requiring it before authority is circular.

The resolution is to distinguish three concepts that the current name `ExecutionAuthorization`
partly collapses:

1. **authorization assessment** — non-granting evaluation of a candidate against a policy;
2. **dry-run transition proof** — deterministic, non-committing execution over pinned state;
3. **execution permit** — the final, dossier-bound capability actual replay may consume.

Only the third authorizes mutation. The first two are evidence.

## 2. Canonical chain

```text
SourceWitnessSet
  -> CandidateSet
  -> CandidateClaim
  + ResidualFact
  -> ResidualDisposition(non-granting, proof-linked)
  -> AuthorizationAssessment(non-granting)
  -> DryRunTransitionProof(non-committing)
  -> AdjudicationDecision
  -> PromotionDossier
  -> ExecutionPermit
  -> Replay + WriteReceipt + ObservedWriteAudit
```

The five constitutional links remain a compact description: candidate-set accounting is part of
the candidate link; the assessment is the execution-authorization *status* link; dry run is the
proof link; adjudication is the terminal evidence link; dossier sealing and permit minting are the
explicit proof boundary after the chain is complete.

Actual replay is never used to prove its own permission. A replay proof before permit is always a
dry-run transition in an isolated state value. Post-permit committed replay produces receipts that
must match the dry-run transition or invalidate the result.

## 3. Typed carriers

### 3.1 `SourceWitnessSet`

Required fields:

- `source_witness_set_id`: content hash of the canonical record;
- ordered `source_unit_ids` and manifestation/bundle roots;
- source roles and acquisition lanes;
- exact spans/loci used by the claim;
- source-policy/profile fingerprint;
- typed missing/pathology rows.

The ordered list is canonicalized by stable source identity, never discovery order. Missing source
units make the set incomplete; they cannot be omitted from the hash population.

### 3.2 `CandidateSet`

Required fields:

- `candidate_set_hash`;
- construction family and scope id;
- every proposed candidate id;
- every rejected/residual candidate id and reason;
- completeness status and its proof;
- generator id/version/config fingerprint.

The hash covers accepted and rejected candidates. Hashing only the winner would allow a generator
to hide a competing interpretation after authorization.

### 3.3 `CandidateClaim`

Required fields:

- `candidate_claim_id`;
- `source_witness_set_id` and `candidate_set_hash`;
- stable candidate id;
- canonical action family;
- exact typed target address and target-region commitment;
- payload materiality commitment, including explicit no-payload/tombstone semantics;
- temporal, extent, branch, and authority-regime commitments;
- expected migration/recovery/editorial-projection path commitments;
- parser/elaborator/lowerer lineage ids;
- residuals and forbidden shortcuts.

Payload materiality is a digest plus semantic kind, not necessarily public payload text. Two claims
whose visible text is equal but whose action, target, time, branch, or payload semantics differ have
different claim ids.

### 3.4 `AuthorizationAssessment`

This carrier answers “is this candidate eligible to proceed to dry run under policy P?” It never
answers “may committed replay mutate state?”

Required fields:

- `assessment_id`;
- exact `candidate_claim_id`;
- `policy_id` and policy/profile fingerprint;
- status: `eligible_for_dry_run | blocked | unresolved`;
- satisfied, unsatisfied, and forbidden proof clauses;
- strict and permissive dispositions;
- safe default and forbidden shortcuts;
- evidence bundle/root used by the assessment.

It has no `effect_execution_authorization` boolean. Any serialization includes
`grants_execution_permit=false` as a fixed schema fact.

### 3.5 `DryRunTransitionProof`

Required fields:

- `dry_run_proof_id`;
- `candidate_claim_id`, `assessment_id`, and policy/profile fingerprint;
- pinned before-state root and isolated after-state root;
- resolver binding and candidate-resolution proof;
- predicted write receipts, migrations, findings, rejected items, and observed-write audit;
- mutation-boundary and occupancy verdicts;
- determinism replay: at least two equivalent executions or a checker-equivalent proof under the
  declared deterministic runner;
- status: `proved | failed | unresolved`.

A dry run performs the real transition semantics without publishing/committing the after state. It
may use copy-on-write, immutable trees, or a disposable store; isolation semantics are part of the
runner profile.

### 3.6 `AdjudicationDecision`

This link classifies the transition under the policy's comparison regime. Oracle equality is not
universally required.

Closed statuses:

- `source_proof_sufficient` — policy requires no external oracle;
- `agreement_confirmed` — a commensurable independent witness agrees;
- `oracle_suspect` — source proof supports LawVM and the comparison surface is classified suspect;
- `manual_claim_validated` — governed external adjudication satisfies the policy;
- `manual_frontier` — legal/source ambiguity remains;
- `non_commensurable` — surfaces cannot support the requested comparison;
- `rejected` — evidence contradicts the candidate;
- `unresolved` — required adjudication evidence is missing.

Required fields bind the candidate, dry-run proof, comparison manifestations, policy, adjudicator
identity/protocol where external, findings, and dependencies/retractions. A `source_proof_sufficient`
decision still exists as a typed row; absence of an oracle does not become absence of accounting.

### 3.7 `PromotionDossier`

The dossier is the canonical immutable aggregation of the preceding carriers. Its root commits to:

- all carrier ids and schemas;
- all dependency and retraction heads;
- the exact code/checker/profile identities;
- every residual and finding, including non-blocking ones;
- the promotion policy and authority regime;
- a completeness verdict over every required link.

It is invalid if any referenced carrier cannot be loaded, any hash differs, any required link is
missing, any residual lacks one exact independently verified current disposition under the pinned
policy/profile, any such disposition blocks or remains unresolved, or any dependency is
retracted/superseded incompatibly.

Residual fact and disposition are separate monotone records:

```text
ResidualFact
  code
  subject
  detail commitment
  origin
  residual_id

ResidualDisposition
  residual_id
  policy/profile root
  effect = blocks | qualifies | permits
  state = open | resolved | superseded
  resolving proof ids
  evaluated-at head/time when applicable
```

A later phase never closes a residual by omitting it, rebuilding it with
`open=False`/`blocking=False`, or reissuing a claim without its original residual id. It emits a
new disposition binding the exact old residual, exact resolving proof, exact policy/profile, and
the bounded dimension resolved. The dossier retains the fact and every disposition needed to
explain its current derived status.

The strict verifier independently recomputes disposition from the supplied fact, proof, policy,
and applicable head. Producer-authored `PromotionResidual.open` and `.blocking` values remain
integrity-bound legacy assertions during migration, but they do not decide permission. Missing,
surplus, duplicate-current, contradictory, stale-head, or unverified dispositions block. A
supersession appends a new relation; it never erases the prior fact or disposition.

### 3.8 `ExecutionPermit`

This is the only pre-replay object with mutation authority.

Required fields:

- `permit_id`;
- `promotion_dossier_root`;
- exact `candidate_claim_id` and operation materiality commitment;
- pinned before-state root;
- expected after-state root and predicted receipt-set root;
- policy/profile/checker ids;
- permitted mutation region and declared migration/recovery/projection paths;
- branch, authority regime, effective-time scope, and jurisdiction;
- issuance and dependency heads;
- consumption semantics: `single_use` by default;
- status: `valid | consumed | revoked | expired | invalid`.

No free-form detail field participates in validity. Permit identity is content-addressed. Reusing a
permit against a different state root, op, target, time, branch, profile, or receipt set fails
before mutation.

## 4. Permit minting rule

The deterministic permit minter accepts a `PromotionDossier` only when:

1. every required carrier and dependency is present and hash-valid;
2. candidate-set completeness satisfies the policy;
3. assessment is `eligible_for_dry_run` for the exact claim;
4. dry run is `proved` with clean required boundary/occupancy/conservation checks;
5. adjudication status is allowed by the exact policy and authority regime;
6. every residual has one independently verified current disposition under the exact
   policy/profile, and no blocking, unresolved, contradictory, stale-head, retracted, or
   incompatible supersession state remains;
7. the independent checker verifies the dossier and transition leaf vocabulary.

The minter returns `PermitMintResult(permit | rejection)`; rejection is typed and conserved. It
never returns `None`, never guesses missing fields, and never converts a rejected status.

## 5. Apply consumption rule

Committed replay takes `ClosedCanonicalOperation + ExecutionPermit + BeforeState`. Before the first
write it verifies every binding. It then executes through `tree_ops`, collects actual receipts and
observed writes, and compares their roots with the predicted dry-run roots.

Three outcomes are possible:

- exact transition/receipt match: commit and mark single-use permit consumed;
- no write before mismatch detected: reject without state change;
- mismatch discovered after provisional writes: discard the isolated transaction and emit a hard
  promotion/replay violation. Partial publication is forbidden.

The implementation therefore needs transactional or immutable-state semantics at the commit seam.
“Write landed” can never mint or retroactively validate a permit.

## 6. Groups, conflicts, and multiple operations

- A source-atomic group has one group claim/dossier/permit committing to its ordered member set.
  Member permits cannot bypass group atomicity.
- Independent operations may have separate permits but the batch planner commits to the ordered
  permit set and before-state sequence.
- Same-moment incompatible ops require an explicit precedence/adjudication proof before either
  permit is minted. Lexical or container order is not such a proof.
- A candidate-set hash changes whenever a competing candidate is added, removed, or reclassified;
  all dependent assessments/proofs/permits become stale.

## 7. Retraction and lifecycle

Evidence is append-only, but permit validity is not monotone. A retraction/supersession event does
not erase a dossier; it changes the dependency head and invalidates unconsumed permits. A consumed
permit remains part of history, while its resulting legal state is marked affected and must be
recompiled/re-adjudicated under the correction policy. Silent historical rewriting is forbidden.

Permit status is derived from the permit plus the current dependency/revocation ledger. A serialized
`valid=true` bit without the ledger head is not authoritative.

## 8. Migration from current `ExecutionAuthorization`

The current carrier is explicitly documented as a reporting/evidence contract but also appears on
apply-path operations. Migration proceeds without a flag day:

1. introduce the new carriers observation-only and project current facts into incomplete dossiers;
2. emit a named residual for every unbound field (`input_node_ids`, policy, candidate-set hash,
   payload/time/branch materiality, dry-run, adjudication);
3. make apply accept an optional permit in observe mode and compare it with current authorization;
4. mint permits for a narrow synthetic + real-corpus family with complete proofs;
5. strict mode requires permits for that family; permissive mode retains explicit legacy rejection
   or recovery accounting;
6. expand family by family;
7. delete apply control flow based on the transitional `ExecutionAuthorization` booleans;
8. retain `ExecutionAuthorization` only as a projection of assessment/permit status, or version and
   retire the schema.

At no point may missing dossier facts be filled from `detail`, raw text, oracle output, or a landed
write receipt.

## 9. Required proof matrix

The implementation is not complete until production-path tests prove:

- claim A assessment/permit cannot gate claim B;
- same op id with different target/action/payload/time/branch does not collide;
- adding a losing candidate invalidates candidate-set-dependent artifacts;
- missing source unit, proof, adjudication, or dependency blocks permit minting;
- dry-run after-state or receipt mutation is rejected;
- checker/profile/before-state mismatch blocks before write;
- actual receipt/observed-write mismatch rolls back without publication;
- group member cannot execute outside its group permit;
- retraction invalidates unconsumed permits and taints consumed history visibly;
- projection/overlay/report booleans cannot be substituted for a permit;
- strict mode blocks every incomplete-chain case through the full production lane;
- permissive mode preserves the exact residual and never silently authorizes.

## 10. Resolved architectural questions and remaining work

Resolved here:

- authorization status before dry run is non-granting;
- final authority is a sealed, dossier-bound execution permit after proof/adjudication;
- the permit subject includes the complete operation materiality and state context;
- dry-run proof is isolated and cannot self-authorize committed replay;
- oracle agreement is policy-dependent evidence, not universal authority;
- retraction changes validity without erasing historical evidence.

Still implementation/proof work:

- exact dataclass/schema placement and compatibility versioning;
- transactional/immutable commit adapter for every replay frontend;
- small independent checker and closed transition vocabulary;
- family-by-family permit promotion and removal of transitional boolean control flow;
- corpus measurement of which current operations can produce complete dossiers.
