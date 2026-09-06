> **Status (2026-08-24):** Current. Kind: Normative binding/admission/
> transition subowner. Authority: exact-prestate candidate closure, binding,
> ephemeral admission, isolated transaction, witnessed structural mutation,
> atomic legal-state consequences, nominal transition computation, and
> independent checking under `LAWVM_SEMANTIC_SPINE.md`. Owner: LawVM semantic
> architecture. Review base:
> `d9fff42d94a61c2b99ad43e566f29bef5f7b8a99`. Successor: none.

# LawVM exact binding, admission, and atomic transition

## 0. Owned proposition

This owner closes the last mutation boundary between a checked plan and a
checked legal-history successor:

```text
checked compiled occurrence
+ plan-bound executable attempt and planning envelope
+ exact immediate legal/identity prestate
  -> complete exact candidate population
  -> exact binding or typed non-positive terminal
  -> private isolated transaction
  -> fresh process-local admission
  -> exactly one witnessed write or witnessed no-write
  -> closed candidate legal-state consequence product
  -> transition-local validation
  -> atomic commit or rollback
  -> nominal transition computation and complete account
  -> independent transition check
  -> checked history ingress
```

The nominal transition computation has exactly one outcome:

```text
TransitionApplied
TransitionBenignNoWrite
TransitionRejected
TransitionWithheld
TransitionUnavailable
TransitionContradicted
```

Only a checked `TransitionApplied` or checked operation-defined
`TransitionBenignNoWrite` may enter the qualified history owner. Operational
failure-before/failure-after-and-rollback detail stays in the complete account;
it does not create a second outer outcome hierarchy. Neither a producer object
called “sealed” nor a retained admission decision is a checked result.

Every checked outcome nevertheless receives exactly one history-ingress
disposition. `TransitionApplied` produces one successor occurrence;
`TransitionBenignNoWrite` produces the family-defined head-preserving/no-write
disposition. Rejected, withheld, unavailable, and contradicted outcomes
produce typed attempt dispositions and zero successor state occurrences. A
non-positive result may not disappear merely because it cannot advance state.

Zero successor occurrences is a cardinality disposition, not proof of
non-effect. A failed required effect retains its exact subject, instant,
unresolved influence, and blocking account through rollback and history
ingress; only a separately checked discharge relation can remove current
blocking influence.

## 1. Permanent distinctions

```text
planning envelope
  != exact candidate population
  != selected binding

source target claim
  != current target occurrence

address, label, text, digest, eId, or object identity
  != provision identity

binding decision
  != mutation admission

admission decision
  != reusable capability
  != successor state
  != write receipt

private candidate state
  != committed successor state

producer receipt
  != observed write audit
  != independent transition check

structural consequence
  != topology consequence
  != identity consequence
  != legal-negative consequence

nominal computation
  != checked computation
  != history occurrence
  != retained artifact
```

Each proposition may cite the prior one by exact root. It may not recompute or
silently repair the prior proposition.

## 2. Exact transition subject

An action-family-specific `TransitionRequest` binds:

```text
checked compiled occurrence reference
plan-bound executable-attempt reference
planning binding envelope and plan relation/group references
exact immediate LegalStateValue reference and root
exact current identity/assignment state where required
exact current legal-negative state where required
exact current legal topology where required
action-family transition profile
binding policy
admission policy and strictness profile
transaction isolation profile
required consequence profile
request root
```

The `TransitionSubject` closes those values and their checks before candidate
generation. It contains no raw source text, parser, oracle, mutable serving
alias, timeline map, materializer, output sink, retained admission, or
portable execution authorization.

The action, payload, target claim, legal moment, branch, and group semantics
come only from the checked compiled occurrence and plan. Binding cannot change
them.

## 3. Exact-prestate binding

### 3.1 Complete denominator

The binder enumerates every current positive occurrence inside the finite
planning envelope before deciding eligibility. For a section-target family,
that means every section occurrence in the envelope, not only label matches.
Each occurrence receives an intrinsic snapshot-local coordinate sufficient to
preserve duplicates and byte-identical nodes without claiming cross-state
identity.

One `ExactBindingCandidateRow` contains:

```text
snapshot-local occurrence reference
exact resolved legal path/locus
candidate subtree/value root
occupancy class
target-kind disposition
scope/envelope disposition
source-target predicate disposition
identity/assignment predicate disposition when in profile
eligibility terminal and reasons
candidate root
```

The population includes eligible and ineligible rows. No-match, ambiguity,
wrong kind, outside envelope, duplicate label, unavailable identity, and
predicate contradiction do not erase the denominator.

### 3.2 Binding result

The closed binding result is:

```text
BindingExactlyOne
BindingNoEligibleCandidate
BindingWithheldAmbiguous
BindingUnavailable
BindingContradicted
```

`BindingExactlyOne` names one row already present in the complete population.
Every other result names the relevant rows and reasons.
`BindingNoEligibleCandidate` is not automatically benign or rejected; the
family transition policy owns that later classification. An exact target may
not be selected by broadening beyond the envelope, privileging a familiar
address level, choosing the first/last row, or deduplicating equal values.

The binder is pure. It does not mutate, parse source, consult rendered or
official text, rerun planning, change action/payload, establish lineage, or
grant admission.

### 3.3 Independent binding check

The binding checker independently enumerates the expected occurrence
population from the immutable exact prestate and the closed envelope/profile.
It recomputes every row, terminal, selection, conservation equation, and root.
It does not trust the producer's filtered population or call its candidate
generator.

## 4. Ephemeral process-local admission

Admission answers only:

> May this exact compiled, planned, uniquely bound attempt mutate this exact
> current state in this isolated transaction now?

It is evaluated after transaction creation and immediately before the first
write. The admission subject binds:

```text
compiled occurrence root
plan-bound attempt and envelope roots
binding population and decision roots
exact transaction prestate root
required upstream check roots
required consequence profile
admission policy/profile
isolated transaction identity
```

A positive gate is stack-local, one-shot, process-local, nonserializable,
noncacheable, nontransferable, and consumed within the same lexical
transaction scope. It contains no successor state and cannot be stored in a
transition request or retained account. Any state-head or subject change
requires a fresh admission.

The retained `AdmissionAttemptAccount` records that the gate was evaluated,
which proofs were required, and why it admitted or rejected. It is evidence
only. It cannot be converted back into a gate.

The nominal admission decision is a closed result:

```text
AdmitCurrentAttempt
RejectCurrentAttempt
WithholdCurrentAttempt
AdmissionUnavailable
AdmissionContradicted
```

Only `AdmitCurrentAttempt` creates the ephemeral stack-local gate. A retained
encoding of that result records the attempt but is not the gate. Ambiguous
binding or policy conflict withholds; missing required input is unavailable;
an internally inconsistent subject/account is contradicted. These terminals
must not collapse into a boolean or a generic rejection.

Admission is not a checker pass, assurance seal, dry run, `ExecutionAuthorization`,
receipt, confidence score, boolean on an author-carried object, or generic
capability. A dry-run mutation may be diagnostic evidence but cannot create
or stand in for the real gate.

## 5. Isolated one-shot transition

### 5.1 Private transaction

`TransitionTransaction` owns exclusively held immutable prestates and private
candidate successors for all required state components. Nothing inside it is
visible to the serving history or caller until commit.

The sequence is fixed:

```text
capture and verify exact prestates
construct complete binding and checked binding result
open isolated transaction
evaluate fresh admission
perform one witnessed action-family write or witnessed no-write
construct every required structural/topology/identity/negative consequence
run transition-local validators
freeze nominal outcome and complete account
commit all required consequences or roll back all
```

With immutable values, rollback means returning the exact prestates and
publishing none of the private candidates, receipts as landed history,
identity events, negative-state occurrences, or timeline rows.

### 5.2 One mutation owner

Each action family has exactly one semantic mutation primitive. For the first
whole-section Replace family it is `replace_at_witnessed`. Admission may check
the closed payload, selected path, occupancy, roots, and invariants, but it may
not call a second `replace_at` to predict and retain the successor state.

The witnessed primitive produces the candidate structural value, `WriteReceipt`,
and `ObservedWriteAudit` from the same actual write. A second executor, a
reconstructed write from an admission account, or a comparison of separately
executed candidate states is forbidden.

Operation-defined idempotence may yield a `TransitionBenignNoWrite` only when an
independently checked, source-owned family proposition matches the exact
planned occurrence and selected prestate, and the same witnessed primitive
proves unchanged state with the required no-write receipt/audit. Equal roots,
rollback, pre-execution equality alone, or a dry-run result do not prove that
the required effect is benign.

### 5.3 Mutation boundary

The transition-local validator reconstructs the immutable before/after diff
and proves:

```text
changed_paths subset of declared target/migration/recovery/editorial regions
receipt paths equal observed structural differences for the action profile
all unchanged complement regions retain equal roots
no undeclared sibling, parent, compartment, or state-component mutation
```

It may reject a private candidate but may never repair it. A failed-after
candidate rolls back and remains visible in the account without becoming
legal history.

## 6. Atomic consequence profiles

Every family declares the complete state-component product it must construct.
Unavailable required consequences prevent structural commit. Closed topology
consequences and their checker contract are owned by
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md); this
transition owner computes them atomically with the other required components.

### 6.1 First structural Replace profile

The initial Finland whole-section Replace qualification preserves outer
structural placement and replaces the complete selected subtree with the
compiled payload; its required and unestablished consequences are:

```text
structural consequence       required: same outer placement, exact payload subtree
topology establishment       NOT_COMPUTED in the structural-only profile
identity consequence         explicitly not represented
legal-negative consequence   not applicable
```

This profile proves exact outer structural placement, equality of the
complete replaced subtree to the compiled payload, and preservation of the
structural complement. It permits payload-owned descendant topology changes
and establishes neither complete legal-topology equality nor provision
continuity. The topology owner distinguishes SubtreeTopologyReplaced from
TopologyPreserved; an established topology consequence requires that
owner's checked state components and is outside this structural-only
qualification. “Negative consequence not applicable”
means that this Replace transition creates no new negative-state occurrence;
it does not mean that the closed prestate or successor may omit the active
negative-state component required by its legal-state value profile.

### 6.2 Identity-qualified same-slot Replace

After exact imported identity and same-slot continuity qualify, the profile
requires atomically:

```text
structural replacement
same incarnation continues
one semantic version occurrence advances
current assignment remains valid at the exact slot
negative consequence not applicable
```

If continuity or version advancement is unavailable, no structural successor
lands under the identity-qualified profile. The structural-only profile may
continue only as a separately selected, explicitly weaker proposition.

### 6.3 Exact permanent repeal

The first permanent-repeal profile requires atomically:

```text
exact positive occupant removed
topology consequence: PositiveOccupantRemovedLocusRetained
address-locus legal-negative occurrence opened
identity consequence explicitly outside profile or qualified closure variant
```

Null content, tombstone projection, or omission from a map is not the negative
consequence. A retained locus and a retired locus are different topology
consequences; this first permanent-repeal profile retains the locus and opens
vacancy. A later structural-retirement profile must use
`LocusSubtreeRetired` and cannot open vacancy over the retired locus. If the
required topology and address-negative state cannot both be produced and
checked, the removal rolls back.

### 6.4 Reassignment and group profiles

Move, renumber, split, merge, and other lineage-bearing families declare
their complete source/destination occupancy, assignment closure/opening,
continuity, collision, and structural products. Required atomic groups share
one transaction and commit once. A loop of independently admitted member
writes does not prove group atomicity.

## 7. Nominal computation and account

The producer returns an action-family-nominal computation, never a generic
bag and never a self-certifying “sealed” result. An applied structural outcome
contains:

```text
exact transition subject reference
complete binding population and result references
admission-attempt account reference
before legal/identity/negative state roots
private candidate consequence roots, including topology when required
write receipt and observed-write audit references
mutation-boundary report
transition-local validation result
commit or rollback terminal
after legal/identity/negative state roots when committed
outcome root
```

The complete account conserves every candidate, proof requirement, admission
terminal, write/no-write/failure, state-component consequence, audit,
validation, and publication-to-history disposition.
On rollback it also retains a typed write-ledger rollback row, the exact
returned prestate roots for every component, and proof that zero commit
receipts, committed consequence rows, successor occurrences, or history-head
advances escaped. Attempt/audit evidence remains distinguishable from landed
history.

Keep distinct:

```text
binding population root
binding decision root
admission-attempt account root
transaction prestate root
receipt root
observed-write-audit root
structural/topology/identity/negative consequence roots
transition outcome root
transition account root
computation root
independent check root
checked transition reference
history occurrence/head root
retained artifact root
```

A diagnostic wording change does not change the legal outcome. A candidate,
binding, prestate, write, required consequence, commit decision, or after-state
change does.

## 8. Independent transition checking

The independent checker consumes immutable prestates, the checked upstream
subject, the nominal computation, and the complete account. Without calling
the binder, admission evaluator, executor, `replace_at`, `replace_at_witnessed`,
or another tree mutation helper, it reconstructs:

- the complete candidate denominator and every disposition;
- the exact binding terminal and selected row, if any;
- admission subject equality and proof-requirement closure;
- the immutable before/after structural diff;
- unchanged complement roots;
- receipt-to-diff and observed-audit correspondence;
- mutation-boundary coverage;
- required structural, identity, and negative consequence products;
- rollback or all-component commit behavior, including the typed write-ledger
  row, exact returned prestates, and zero escaped commit/consequence/history
  rows;
- population and account conservation; and
- outcome, account, computation, and check roots.

It must reject missing/surplus candidates, duplicate suppression, first/last
selection, forged roots, altered terminals, coherently rehashed wrong accounts,
receipt/diff mismatch, escaped failed candidates, partial consequence commit,
missing rollback evidence, a poisoned postwrite validator leaking any private
candidate, and a retained admission being treated as authority.

Checker independence is explicit and proposition-scoped. A checker that only
recomputes producer-carried hashes is a structural integrity check, not an
independent transition proof. Its positive status must remain correspondingly
limited.

## 9. Current Finland direct-family nucleus

The Finland exact whole-section Replace route is a plan-bound
`DIRECT_FAMILY` nucleus:

```text
FinlandCheckedCompiledExactSectionReplace (checked W2A handoff)
  + FinlandCheckedActualEnactedFixedDatePlan (checked plan, in the context)
  -> one FinlandPlannedExactSectionReplaceSubject per checked plan member
     (paired occurrence/action, compiled construction, qualified instant)
  -> FinlandExactPrestateBinding over the complete immediate-body envelope
  -> fresh stack-local admission immediately before the sole witnessed write
  -> one nominal FinlandStructuralReplaceTransitionComputation
     (six outer species; complete failure/rollback evidence)
  -> independent computation check before the next private prestate
  -> independent sequence check
  -> one disposition per checked outcome (consumer)
  -> independent consumer-result check
  -> positive fold installation, or a typed blocked result
```

The checked plan is the semantic iterator: the seal walks the plan members in
checked order and joins each to exactly one compiled occurrence in the checked
handoff. The member population remains correspondence and evidence; it no
longer supplies executable actions. The binder enumerates every section
occurrence of the immediate body, preserves duplicates with snapshot-local
coordinates, and emits one terminal per candidate. Admission is evaluated in
the write stack frame from the freshly checked binding and the exact subject;
no retained decision authorizes a write. `replace_at_witnessed` is the only
executor. Each computation is independently checked (subject/plan/handoff
join, denominator and binding, immutable pre/post evidence, idempotence,
receipt/audit/boundary, structural frame, rollback, roots) before its private
successor becomes the next attempt's prestate. The outer terminal is the
six-way algebra of §0 with precedence Contradicted > Unavailable > Withheld >
Rejected > positive; a benign no-write requires the complete family-owned
idempotence proof of §5.2, never equal roots. Every negative computation
carries unresolved required-effect influence and explicit rollback evidence.

It remains transitional for exact reasons:

1. The structural proposition is exact outer placement, exact compiled payload
   subtree, and unchanged structural complement (§6.1). Legal-topology
   establishment stays `NOT_COMPUTED`; no identity or negative-state
   consequence is represented.
2. The consumer emits history-ingress dispositions with detached landed
   content, but the maintained history consumer, version/head/index writes,
   the plan-excluded and upstream zero-output history denominator, and the
   end-to-end plan/history/PIT joins remain the 2D owner's.
3. The route is still request-driven; the ordinary maintained path remains
   compatibility `ResolvedOp` execution and `lo_ops` transport.

These are witnessed successor obligations, not permission to bypass the
route or to reintroduce a planless executor.

## 10. Finland-first convergence sequence

The first implementation remains Finland-local and uses the existing real
witnesses `2026/87 -> 2023/127` §§3–4 and
`2026/100 -> 2024/716` §1, with nearby negative cases.

Converge in place (steps 1–7 are landed by the plan-bound transition cut;
8 belongs to the 2D history cutover; 9 remains a later profile):

1. Census every binder, admission, transition, checker, consumer, and
   compatibility reconstruction at the then-current head. (landed)
2. Enumerate every section occurrence inside the closed envelope, preserve
   duplicates with snapshot-local coordinates, and emit one terminal per
   candidate. (landed)
3. Cut the real selected-family binder to that complete population; delete
   label-filtered target reconstruction and empty-on-ambiguity accounting.
   (landed)
4. Create admission inside the private transition immediately before
   `replace_at_witnessed`, from the exact planned subject. (landed)
5. Delete `_dry_run_after_state`, predicted after-state ownership, retained
   positive admission from the attempt carrier, repeated dry-run execution,
   and tests whose only subject is that predecessor. (landed)
6. Return a nominal Finland Replace transition computation and complete
   account with the six-way outer terminal; no producer "seal" survives as
   a completion gate. (landed)
7. Check each computation independently from the immutable prestate and the
   actual computation bodies before the next attempt, then check the
   complete sequence and the consumer result; poison shared helpers to prove
   isolation. (landed)
8. Admit only the checked transition dispositions to the maintained history
   consumer, prove complete parity, and delete selected-family `ResolvedOp`
   or source-order reconstruction at that seam. (2D)
9. Stop before claiming same-slot identity continuity. Qualify it as the next
   distinct consequence profile with its own real and negative witnesses.

There is no second transition framework, runtime parity selector, generic
transition registry, portable gate, or new durable schema. Scaffolding is
deleted when the real owner takes over.

## 11. Qualification matrix

The first family requires at least:

- complete empty, singleton, absent, wrong-kind, duplicate-label,
  equal-content, nested-envelope, outside-envelope, and unavailable-prestate
  populations;
- selected exactly one, no eligible, ambiguous, unavailable, and contradicted
  binding terminals;
- stale-state, wrong occurrence, wrong plan, wrong profile, missing proof, and
  transaction-identity admission rejection;
- applied, operation-defined no-write, failed-before, failed-after-and-rolled-
  back, unavailable, and contradicted transitions;
- mutation-boundary sibling/parent/compartment poison cases;
- missing/surplus candidate rows and duplicate-suppression tampering;
- forged receipt/audit/diff, coherent rehash, escaped private candidate, and
  partial consequence commit tampering;
- input reordering, repeated object identity, hash-seed, worker-order, and
  cache perturbations; and
- a full production-path guard-liveness case for each blocking family.

The second semantic falsifier is one exact whole-node permanent repeal that
must atomically open checked address-locus negative state. If the model cannot
roll back the structural removal when negative-state production fails, it is
not an atomic transition model.

Stop and re-adjudicate if binding must reopen source meaning, admission must
persist across a state change, a family needs two mutation implementations,
the checker must execute the operation, a required consequence can land later
than the structural result, or rollback cannot prevent a failed candidate
from entering history.

## 12. Portability, handoffs, and nonclaims

Action-family bodies, target idioms, candidate predicates, and first
implementations remain frontend-local. Core owns proven-shared immutable
state, tree primitives, receipts/audits, mutation-boundary law, and later
history/materialization semantics. A second maintained frontend with a
materially different drafting and occupancy regime is required before
promoting the proposition shape into Core.

- Planning input:
  [LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md)
- Compiled occurrence:
  [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md)
- Apply resolver/receipt substrate:
  [APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md](APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md)
- Admission law:
  [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md)
- Legal-state closure:
  [LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md)
- Identity consequences: [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md)
- Negative consequences:
  [LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md)
- Computation/check lifecycle:
  [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md)
- Serving status:
  [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md)

This document introduces no new code, serving cutover, public schema,
persistence, cache, portable mutation authority, general transition kernel,
provision-identity result, legal-negative-state result, or history-primary
architecture. The incumbent selected Finland family and timeline/PIT path
remain serving until separately qualified changes explicitly replace them.
