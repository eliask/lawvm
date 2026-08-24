> **Status (2026-08-24):** Current. Kind: Normative architecture. Authority:
> detailed proposition and phase-owner contract beneath `AGENTS.md` and
> `LAWVM_PIPELINE_CONTRACT.md`. Owner: LawVM semantic architecture. Review
> base: `d9fff42d94a61c2b99ad43e566f29bef5f7b8a99`. Successor: none.

# LawVM semantic spine

This document is the maintained specification of the semantic path from an
exact compiler-source requirement to an exact legal-state answer. It owns the
distinctions and handoffs between source selection, base origin, operation compilation,
planning, binding, transition, state, lineage, history indexing,
materialization, checking, sealing, and claims.

It is a target contract, not a claim that every target type is implemented.
The exact implementation gap is maintained separately in
[LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md).

If this document conflicts with `AGENTS.md`, `AGENTS.md` wins. The pipeline
vocabulary in [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md) owns the
definitions of plane, phase, waist, seam, projection, residual, and authority.
Proposition-specific specifications linked below own their local invariants;
this document owns which proposition belongs to which phase and forbids one
owner from taking another owner's facts.

## 1. Spine theorem

The legal-state path is:

```text
candidate-neutral compiler-source requirements
  -> complete checkpointed candidate universe
  -> immutable selected compiler-source set or typed frontier
  -> exact selected-source reads or typed frontier
  -> complete source-compilation plan or typed terminal
  -> proposition-specific source-unit computations and member terminals
  -> checked whole-work compiled program or typed frontier
  -> effective-time plan membership or typed terminal
  -> exact-prestate target and lineage binding or typed terminal
  -> process-local admission for the exact attempt and current state
  -> isolated legal-state and lineage transition
  -> checked transition outcome and complete account
  -> timeline producer terminal and zero-or-more output occurrences
  -> frozen serving history/index and placement account
  -> total point-in-time selection and assembly
  -> exact legal-state value or typed frontier
```

The assurance path is orthogonal:

```text
exact claim + exact producer
  -> proposition-specific outcome + complete account
  -> exact checker questions
  -> one outcome per required checker
  -> seal evaluation
  -> optional assurance seal
  -> optional retained artifact under a named consumer lifecycle
  -> optional exact-context reuse
  -> separately evaluated outward claim
```

No arrow may be bypassed by reaching back to a lossier representation. No
object on the assurance path grants mutation authority. An execution attempt
is admitted only by the phase-local gate bound to the exact operation subject,
current state, profile, and transaction.

## 2. Permanent distinctions

The following are different semantic objects even when a current Python type
or compatibility surface combines them:

```text
source record
  != source manifestation
  != acquired artifact
  != extracted source unit
  != source revision
  != compiler-source requirement
  != source-use candidate
  != selected compiler-source use
  != selected-source read

source member occurrence
  != compiled operation occurrence
  != whole-work compiled program member relation
  != plan-bound attempt
  != exact-prestate binding
  != admission decision
  != transition outcome

source-declared target claim
  != planning target envelope
  != exact current-state candidate population
  != selected bound target

legal-state value
  != legal history head
  != timeline output occurrence
  != timeline map coordinate
  != materialized query result

provision entity
  != provision incarnation
  != semantic version occurrence
  != address assignment
  != snapshot-local node occurrence
  != final timeline output occurrence

positive legal node
  != negative legal region
  != absence-version occurrence
  != selected legal absence
  != no version at the queried instant

proposition computation
  != producer identity
  != dependency closure or current freshness result
  != operational run/telemetry record
  != checker result
  != assurance seal
  != retained artifact or encoding/retention record
  != outward claim evaluation
  != mutation admission

source-compilation plan
  != effective-time HistoryPlan

base-source set
  != enactment-genesis programme
  != imported legal-state snapshot
  != planner-owned base-history origin

source gap
  != proved legal absence
  != outside an explicitly scoped product

compiler-relevant source order
  != intrinsic source/member identity
  != legal effective-time order

whole-work compiled program
  != source-order working tree
  != transition result
  != legal history or materialized state
```

These distinctions are type boundaries. A root or identifier for one may join
to another through a checked relation; it may not be reused as the other's
identity.

## 3. Common computation lifecycle

There is one common claim/producer/check/seal/reuse law and no universal
semantic result dossier or runtime base class. The detailed subowner is
[LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md).
Exact dependency closure, present-time freshness, checked reuse, invalidation,
and current-population reconstruction are separately detailed in
[LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md).

### 3.1 Exact proposition

Every semantic owner declares a proposition specification and one exact claim
instance. The claim fixes the subject, declared input population, explicit
policy/profile binding or explicit absence, and closed unique dependency-role
bindings. A change to any load-bearing element creates a different claim.

Logical common shape:

```text
PropositionSpec
  proposition family and version
  exact input contract
  exact output and unavailability variants
  proposition-specific account type
  identity, order, equality, and totality laws

StageClaimIdentity
  proposition spec reference and claim-recipe id
  exact subject root
  input-population root
  explicit policy/profile bindings
  closed dependency-role bindings
  claim root
```

Confidence, producer implementation/runtime, checker status, seal status,
artifact/codec identity, cache state, mutation admission, telemetry, and
public wording do not enter claim identity.

### 3.2 Producer and nominal computation

Producer footing is separate from the semantic question:

```text
StageProducerRecord
  producer id
  implementation and execution-profile roots
  closed implementation-dependency bindings
  producer root
```

Operational telemetry is a separate run record and does not enter producer
identity. Two producers may answer the same claim; the same producer may answer
different claims.

Every stage then owns a nominal computation, closed outcome algebra, and exact
account:

```text
MaterializationComputation
  header: StageComputationHeader(claim, producer)
  outcome: MaterializationOutcome
  account: MaterializationAccount

SourceReadComputation
  header: StageComputationHeader(claim, producer)
  outcome: SourceReadOutcome
  account: SourceReadAccount
```

There is no global `T | None`, universal produced/unavailable enum, or runtime
`PropositionResult[T, A, U]` container. Each proposition defines its adverse
outcomes and prevents cross-proposition outcome/account substitution by nominal
construction. The account owns the proposition's exact evidence, findings,
residuals, coverage, assessments, and population laws.

After construction, an external reference commits the distinct roots without
creating a self-commitment cycle:

```text
StageComputationRef
  claim root
  producer root
  outcome root
  account root
  computation root
```

The computation reference contains no checker result, artifact commitment,
cache status, outward claim, or mutation admission. Programming defects remain
exceptions; valid adverse domain states are proposition-specific outcomes or
account terminals.

### 3.3 Total accounting

Each owner declares its denominator before it derives positive results. Every
member receives exactly one terminal. The account includes all accepted,
rejected, withheld, unresolved, unavailable, benign, and zero-output members.

An account over only successful rows is incomplete even if every emitted row
is valid. An empty population is an explicit typed population with a root, not
an omitted field or an empty-string default.

### 3.4 Checking, sealing, retention, reuse, and claims

The expected checker population is fixed before checker execution. Every
required checker receives exactly one outcome:

```text
CheckPassed
CheckContradicted
CheckUnavailable
```

A checker infrastructure failure is an operational failure outside the
semantic check result. It blocks a passing seal but cannot be converted to a
pass or erase the frozen computation. A checker consumes that computation and
cannot change it. A checker may claim independent semantic recomputation only
when its dependency boundary
excludes the producer's semantic implementation. Shared codecs, nominal types,
hash primitives, and invariant specifications are allowed only when the check
profile declares them. Each proposition owns a nominal check result and checked
wrapper, so a check for one proposition cannot be attached to another.
Formal tools participate only through the proof-strength, total-projection,
and non-authority rules in
[LAWVM_PYTHON_VERIFICATION_EXTENSION.md](LAWVM_PYTHON_VERIFICATION_EXTENSION.md);
a bounded model, concrete-instance validation, and universal theorem remain
different claims.

A seal binds one exact claim and computation, required checker population,
checker outcomes, seal profile, and limitations. Assurance sealing and retained
bytes are different lifecycle objects: an artifact additionally binds a named
codec, exact payload digest/length, retention policy, and real consumer. Neither
implies public retention, currentness, completeness outside the claim, legal
authority, or mutation permission.

Reuse reconstructs a complete current dependency closure and evaluates current
freshness before it compares a checked prior computation. Retained reuse also
strictly decodes and validates the retained artifact. A cache lookup or intact
artifact is only a candidate, never dependency proof. Exact reuse returns the
whole outcome and account; population incrementality freshly enumerates the
current universe, accounts for removed prior units, and rebuilds the aggregate.
No reuse decision grants replay or mutation admission. Storage IO, locking,
and atomic publication belong to a boundary profile, not semantic Core.

An outward claim is a separate proposition. Broad completeness or currentness
claims require an independently owned expected universe or external anchor;
the producer's own output population cannot prove its completeness.

## 4. Phase-owner contracts

### 4.1 Compiler-source-selection owner

The source owner answers:

> Which exact immutable source revisions satisfy every candidate-neutral
> compiler-input requirement for this exact compilation claim, checkpoint,
> policy, and work binding?

The detailed subowner is
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).
It distinguishes logical source, manifestation, acquired artifact, extracted
unit, unit revision, source legal function, compiler requirement, candidate,
selected use, selected-source read, and currentness. It owns a complete
checkpointed candidate universe, one disposition per candidate, one outcome
per required use and requirement group, and an immutable selected set or typed
frontier.

The source owner may use officiality, manifestation, availability,
supersession, correction, and review facts. It may not select a source because
parsing succeeds, replay matches an oracle, a preferred URL responds, or a
later stage happens to need its bytes. Currentness is checkpoint-bound; it is
never ambient `latest`.

Checkpointed candidate-metadata closure, current selected-read availability,
and downstream compilation availability are separate propositions. The
intrinsic selected-source reference excludes the complete candidate universe;
the selection-decision/account root commits it. Adding a clearly excluded
candidate therefore changes the decision but not the selected-source
reference, while an equally admissible candidate yields ambiguity.

Once selected, the compiler input is immutable. A frontend may not silently
open another source or rerun selection when the selected occurrence cannot be
read or parsed. It emits a typed unavailability or residual and preserves the
failed use in the account. Historical selection and currentness are separate
propositions; a currentness result may invalidate reuse but cannot rewrite the
historical set.

A boundary reader may fail over between physical providers only for the same
selected revision/manifestation/use and expected digest. Its LawVM-owned bytes
form a semantic read value distinct from the provider-attempt account. A
separate compiler-input binding proves those exact bytes reached the intended
source-unit compiler; no path, archive, candidate set, or fallback callback
crosses that semantic waist.

The substrate currently contains more than one source-model lineage. Their
semantic convergence must replace duplicate ownership rather than add a third
hierarchy.

### 4.2 Source-compilation program and occurrence owners

Source compilation consumes the immutable selected set and exact selected
reads from §4.1; it never selects or substitutes sources. It contains four
distinct propositions: one complete plan over the selected source-use
population, one exact base-origin computation,
one nominal computation per amendment/standalone source unit, and one
whole-work program assembly. The plan/unit/program subowner is
[LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md);
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md) owns the exact
base-source/genesis/import boundary.

#### 4.2.1 Source-compilation plan

The source-compilation planner answers:

> Which selected source units are compiled, under which source dependency and
> compiler-order relations, with what disposition for every unit?

It freezes the complete selected base/amendment/standalone source-input
population and a partial dependency order. It contains no replay state,
mutable/current tree, target occupancy, legal effective-time order, oracle
selection, mutation callback, timeline, PIT query, or output sink.

Source compilation order is not legal history order. Directory, acquisition,
record-list, dictionary, or worker-completion order is never semantic unless a
named source relation owns the edge.

#### 4.2.2 Base origin

Base origin is the special source-to-state boundary described by
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md). It closes exact
base-source roles and compartments through nominal source-set and elaboration
computations, preserves source gaps as gaps, and produces either a checked
enactment-genesis programme or a checked imported legal-state snapshot.
Separate source-set, elaboration, legal-state, mode, and compatibility-
projection checks establish one semantic origin with one-way incumbent
adapters. Enactment source is not automatically one simultaneous in-force
state; a later amendment payload cannot be retrojected into original genesis.

#### 4.2.3 Source-unit compilation and compiled occurrence

The operation compiler answers:

> What exact legal-language program did this exact selected source member
> compile into?

One source-member occurrence produces one deeply immutable compiled operation
occurrence or one typed terminal. The occurrence owns:

- the exact selected source-use and member occurrence references;
- canonical action family and complete payload;
- the source-declared target claim and affected work;
- temporal, applicability, branch, and source-owned lineage claims;
- compilation policy/profile and intrinsic occurrence identity;
- the member's findings, residuals, and terminal.

It does not own a live tree path, an exact current target, prestate occupancy,
plan membership, admission, transition outcome, timeline row, or materialized
state. An unspecified source scope remains unspecified; it cannot silently
become a body-root or statute-wide target.

The compiled occurrence is the only later semantic source for action, payload,
and source target meaning. Later phases may carry source text as evidence but
may not reconstruct a replacement operation from raw prose, compatibility
`ResolvedOp` fields, or rendered text.

Each source-unit computation also owns its physical formula/source-member
population, one terminal per member, standalone temporal/applicability and
source-lineage claims, contextual-binding requirements, and a
multiplicity-preserving source-to-output crosswalk. Amendment and standalone
instrument computations remain nominal rather than entering a universal unit
result union.

#### 4.2.4 Whole-work program assembly

The assembler freezes one frontend-local, plan-ready program containing the
checked base-origin computation reference, complete compiled-operation/event/claim
populations, contextual-binding requirements, source relations, and exact
source-to-program crosswalk. Its complete account conserves every selected
source unit, source member, and program output.

The program contains no live state, bound target, occupancy result, admission,
receipt, transition outcome, timeline/PIT value, oracle agreement, cache, or
artifact identity. A withheld/unavailable source-unit frontier cannot be
projected as a smaller clean program.

The whole-work program plus exact account reference is the sole target input
to effective-time planning. The first implementation stays frontend-local;
Core promotion waits for a second maintained frontend proving the same
proposition.

### 4.3 Effective-time planner

The detailed subowner is
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md).

The planner answers:

> Which compiled occurrences are attempted, at which legal instants and
> branch/applicability contexts, with what dependency, grouping, conflict, and
> withholding relations?

The planner is pure. It consumes the checked base origin, compiled occurrences,
and source-owned graph claims. It emits a complete plan account covering
included, excluded, withheld, conflicting, unresolved, and unavailable
members. Its initial-history handoff is the closed algebra
`PlannedGenesisOrigin | ImportedSnapshotSeed`: only the planner resolves
genesis waves, legal instants, branch/applicability context, and withheld
contingent members.

It may commit conservative target, lineage, and write-region envelopes. An
envelope bounds later candidate generation; it is not the exact live-state
candidate population and selects no current target or identity.

The planner does not read mutable legal state, bind targets, execute
operations, mint provision identity, decide destination occupancy, or derive
precedence from parser/list/dictionary order. Same-instant incompatible writes
remain a conflict unless an explicit legal precedence relation proves an
order.

The plan binds one exact actual-enacted or scenario history domain and one
knowledge checkpoint. It keeps legal moment, checkpoint, and process/viewer
time distinct; closes complete member, relation, wave, group, and contribution
populations; and owns a partial order rather than promoting one deterministic
linearization into legal precedence. A checked contribution may substitute
for an executable attempt only through the exact one-rail substitution law.

### 4.4 Exact-prestate binding

The combined binding/admission/transition subowner is
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md).

The binder answers:

> Within the plan's finite envelope and the exact immediate prestate, which
> exact target and lineage subject are selected, or why can no unique subject
> be selected?

The binding subject includes the exact plan-bound attempt, state profile and
root, branch/applicability context, target claim, and candidate-generation
policy. The binder enumerates a complete candidate population before
selection. Duplicate labels or equal content remain distinct occurrences by
stable snapshot-local coordinates.

The closed result distinguishes at least:

```text
BindingExactlyOne
BindingNoEligibleCandidate
BindingWithheldAmbiguous
BindingUnavailable
BindingContradicted
```

Candidate exclusions remain in the account. Selection may not broaden search
beyond the plan envelope, change action or payload, change the legal instant,
add plan members, or infer identity from address, text, label, order, `eId`, or
object identity.

The denominator is every current positive occurrence inside the finite plan
envelope, not only the producer's label- or predicate-matching subset. Every
occurrence receives a typed terminal before exactly-one selection; absence or
ambiguity cannot erase the candidates that establish it.

The independent binding checker enumerates the expected candidate population
from the immutable prestate and proposition rules; it does not trust the
producer's filtered candidate list.

### 4.5 Process-local admission

Admission answers only:

> May this exact already-compiled and already-bound attempt mutate this exact
> current state now, under this profile and transaction?

Admission is evaluated immediately before the first write. It binds the exact
operation occurrence, plan attempt, prestate root, binding root, required
proof/check results, policy/profile, and isolated transaction. It is ephemeral
and non-serializable. Any state-head change requires a fresh attempt.

Admission is not `ExecutionAuthorization`, a dossier, a seal, a checker pass,
a dry-run token, a receipt, or a capability. A retained admission account is
evidence about the attempt, not reusable authority.

The nominal decision is `AdmitCurrentAttempt`, `RejectCurrentAttempt`,
`WithholdCurrentAttempt`, `AdmissionUnavailable`, or
`AdmissionContradicted`. Only the first creates the ephemeral gate; the
retained encoding of that result remains evidence and cannot recreate it.

The positive gate is stack-local, one-shot, nonserializable, and consumed in
the same lexical transaction scope. It contains no successor state. Admission
cannot execute a second mutation to predict or retain the transition result.

### 4.6 Structural transition owner

The transition owner answers:

> What exact legal-state and lineage successor did the admitted attempt
> construct, and did the observed write stay within its declared boundary?

Prewrite validation, mutation, and postwrite validation are distinct. A
private one-shot workspace holds candidates. The real witnessed tree primitive
performs the structural write. Producer receipts describe the attempted
write; an independent audit observes the before/after difference and checks
the mutation boundary. A prewrite dry run is not a postwrite check.

For the qualified exact whole-node structural family, the outer terminal set
is:

```text
TransitionApplied
TransitionBenignNoWrite
TransitionRejected
TransitionWithheld
TransitionUnavailable
TransitionContradicted
```

Operation-specific failure-before and failure-after/rollback reasons live in
the complete account and do not create an ad hoc second outer hierarchy. A
failed candidate never escapes. With immutable implementation, rollback means
returning the exact prestates and never publishing the private candidates.
Every checked nominal outcome receives one history-ingress disposition;
non-positive outcomes produce zero successor state occurrences but remain in
the conserved attempt account.

When an operation changes lineage, topology, or negative space, all required
state components are constructed and checked atomically. Legal content may not
land first and be patched with lineage or absence afterward.

The transition-local validator is part of this boundary: it may reject the
private candidate before return, but it may not repair a failed candidate.
The independent assurance checker runs later over the frozen result and
account. It cannot rewrite the result, authorize mutation, or create a second
transition-terminal hierarchy.

Each family declares its complete atomic consequence profile. Structural,
identity, assignment, and legal-negative consequences required by that
profile either commit together or all roll back. The first structural-only
Replace profile explicitly reports identity as not represented and negative
state as not applicable; it does not silently claim continuity.

### 4.7 Legal-state value owner

The state owner answers:

> What complete immutable legal-state value exists for this exact work
> expression and closed value profile, or why can no complete value be
> produced?

The detailed subowner is
[LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md).
The complete topology component and its source, transition, materialization,
address, and publication boundaries are owned by
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md). Legal
topology is an ordered locus forest, not merely the positive `IRNode` tree;
positive occupancy, explicit negative occupancy, and identity assignments
remain distinct joins.
The legal instant, predecessor, branch/scenario, and state-divergent authority
or applicability context qualify a separate history head; they do not pollute
value equality. Equal values may therefore occur under distinct qualified
heads.

The target value separates:

```text
complete legal compartments, content, and topology
closed profile-owned normative state components
finite locus universe and active legal-negative state
current identity, lifecycle, address-assignment, and applicability state
  only when required by the exact profile
```

from:

```text
source topology and source bytes
publication/display topology
lineage-event and assignment-event history
serving history and timeline indexes
evidence, findings, oracle comparisons, and projections
```

`IRNode` remains the core tree primitive, but an open `attrs` bag is not a
closed legal-state ontology. Each semantic attribute family migrates to a
typed owner before it can enter a mature state-root profile. Old state roots
retain their exact historical profiles and are never reinterpreted as if they
committed negative space or lineage.

The first closed profile is address-closed and explicitly excludes provision
identity; a later identity-closed profile consumes checked relation-first
identity state and receives a new commitment recipe. A produced state accounts
every declared compartment, component, and locus. Incompleteness, unresolved
conflict, missing prerequisites, and contradiction return distinct
withheld/unavailable/contradicted outcomes rather than a partial positive
state.

After the planner closes genesis instants and waves, an initial legal-state
value is constructed from a checked enactment-genesis programme; imported mode
instead closes the exact snapshot value at its supplied horizon. The state
owner validates each value; it does not decide source-role completeness,
source-to-legal elaboration, genesis timing, or imported-prehistory nonclaims.

All mutation goes through witnessed `tree_ops` over immutable `IRNode` values.
Parsed source trees are acquisition inputs, never mutable legal state.

### 4.8 Provision lineage owner

The lineage owner answers:

> Which established, base-imported, or unresolved identity subject does the
> exact transition act upon; which lifecycle, version-occurrence,
> address-assignment, occupancy, and lineage facts continue, close, or arise;
> and what current identity state and history append accompany the legal-state
> result?

Identity follows a checked relation; an identifier does not establish the
relation. A base checkpoint may import one horizon-limited incarnation without
claiming its original entity or prehistory. The closed subject outcome is
established identity, imported incarnation identity, or unresolved identity.
Continuity is established by the checked transition. Lifecycle closure does
not change identity. Address changes close and open assignments rather than
rekey the incarnation. Evidence, authority, validation, checking, sealing, and
publication do not rekey semantic versions.

The initial shared lifecycle vocabulary is only open/closed. Temporary
suspension, expiry, revival, split, merge, and similar constructions remain
proposition-specific until two maintained frontends prove the same algebra.
Current identity state contains current subjects, lifecycle, assignments,
occupancy, and version references; lineage events and assignment/version
history remain in a separate history owner.

The first executable identity vertical is deliberately serial: an exact-locus
imported bootstrap starts from the checked imported snapshot and legal-state
value; a same-slot exact whole-node `Replace` then proves subject/assignment
continuity while advancing one semantic version; only after that does a
one-to-one reassignment become the first lineage-changing family. Semantic
event identity derives from the intrinsic attempt and exact subject/context,
while its plan-bound coordinate remains execution provenance. Imported base
versions and assignments have nominal imported variants and never fabricate a
genesis event or original assignment opening.

Identity history is an ordered assignment/event algebra, not a timeless
address graph. An ordered, non-overlapping `A -> B -> A` return may be valid
through distinct assignment occurrences; event-dependency cycles,
same-context occupancy conflicts, invalid close/open relations, and
overlapping assignments remain failures. The incumbent global address-cycle
guard is predecessor safety for its chain resolver, not the target identity
invariant.

The complete algebra and migration rules are owned by
[IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md). A source-compiled
lineage claim remains distinct from exact-prestate lineage binding and the
checked lineage result.

The current serving timeline/index may join to checked lineage facts, but it
does not mint provision identity. Late timeline rekeying, native-rebirth
detection, and raw-versus-rekeyed selection are predecessor semantics to be
deleted family by family once transition-owned lineage is qualified.

### 4.9 Legal absence owner

The detailed subowner is
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md).
Permanent repeal is the first concrete negative-space family. It answers:

> Did the admitted transition remove the exact active positive region and
> create one exact state-owned permanent-repeal region, atomically and without
> changing anything outside the declared footprint?

A legal negative region is finite, immutable, rooted, and scoped. Address-locus
vacancy and incarnation closure are independent facts: the first implementable
product claims only exact address-locus negative state, while closure waits for
the lineage owner to prove entity, incarnation, and assignment relations. A
later same-address assignment closes the vacancy interval without reviving the
old incarnation.

Negative state is not `content=None`, a tombstone node, a publication shell,
an `attrs` marker, a closed incarnation, or the mere absence of a modeled
version. No positive-map complement establishes legal absence.

The checked transition removes the positive occupant and creates the immutable
negative-region opening event and complete account atomically. Failed
candidates roll back both structural and negative effects. History indexing
then produces a checked negative occurrence or a typed non-indexed terminal;
`content=None` may project that occurrence for compatibility but cannot be
read back as its owner. Materialization selects `SelectedLegalAbsence` from
the frozen occurrence without source, operation, compile, or migration
reach-back. `NoVersionAtInstant` remains a different outcome.

Publication may render an omitted provision, repealed shell, notice, or range,
but that is a projection with its own account. It cannot become the legal
absence owner.

### 4.10 Timeline output and freeze owner

The serving timeline owner answers:

> Which exact declared producers produced which final version occurrences,
> including zero-output producers and value transformations, and how do those
> occurrences biject to the frozen address-keyed serving map?

The declared producer partitions are:

```text
base occurrences
operation occurrences
temporal-event occurrences
migration occurrences
committed contribution occurrences
```

Every producer receives exactly one terminal:

```text
ProducedEffects
ZeroOutput
Unavailable
```

Every base occurrence must trace to a planned genesis occurrence or an exact
imported-snapshot locus. It does not receive a fake amendment-operation
identity or write receipt.

A producer session is private, one-shot, and bound to one exact producer. It
may create output keys and transform their values, then close once. It may not
discover its producer by reverse-searching final rows or remain open at freeze.

The following remain distinct:

```text
producer occurrence
stable output key
version value
final output occurrence
final map coordinate
private workspace handle
```

Private handles and object identity are mechanical only and enter no semantic
subject or root. Every `CreateVersion` and `TransformVersion` is recorded when
it occurs. Freeze canonically orders the closed entry populations and
co-produces the final `ProvisionTimeline` map and one placement receipt per
final occurrence. A mandatory complete index commits producer partitions,
terminals, effects, transformations, final occurrences, placements, issues,
address population, and coverage.

An independent checker proves the exact bijection between declared producers,
producer terminals, created/transformed outputs, final occurrences, placement
receipts, and final map entries. It does not use the workspace, mutable joins,
or reverse inference from the map.

`compile_timelines_ex` and `ProvisionTimeline` remain the serving history path
until a separately qualified state-history owner replaces them. A future
history shape must feed the same materialization subject and may not trigger
operation re-execution.

### 4.11 Point-in-time materialization owner

Materialization answers:

> For every relevant locus and candidate occurrence in one exact frozen
> serving-history subject, which already-owned legal-state fact governs under
> this closed query; and how do those facts compose into one complete legal
> state or one exact withheld/unavailable result?

The detailed normative subowner is
[LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md). It
closes an immutable `MaterializationSubject` and `MaterializationRequest`,
assigns one disposition across each distinct locus and candidate population,
emits a
`SelectedLegalStateCut`, relates every relevant snapshot pair under a closed
algebra, and assembles a legal-state value without executing operations or
repairing history.

For the first complete-subtree profile, the sole subject provider is the final
timeline compilation result. The locus denominator is one base-root locus plus
one locus per independently selectable timeline; nested snapshot content is
not automatically another selection proposition. Overlapping snapshot pairs
receive explicit relations, while a committed topology partition may prove
cross-component disjointness without quadratic rows. The qualified branch
converges in place inside `materialize_pit_ex`; no second serving materializer
is introduced.

Every candidate occurrence receives one terminal disposition. Every declared
locus receives exactly one outcome:

```text
SelectedVersion
ExplicitlyAbsent
RetainBaseState
NoStateAtQuery
WithheldAmbiguous
Unavailable
```

An empty candidate set is not inferred repeal, expiry, nonexistence, or safe
omission. Legal absence, background restoration, succession, expiry
consequence, and assignment closure require explicit upstream state/history
facts.

Precedence comes only from explicit typed upstream relations. Source order,
operation sequence, list/dictionary order, lexical address order, and producer
order are not implicit legal precedence.

Selection and composition are separate accounts. Upstream version-content
semantics distinguish complete-subtree, sparse-overlay, explicit-absence, and
later facet values. Every overlapping selected pair has exactly one explicit
snapshot relation. Composition consumes committed topology and content
ownership; it does not infer sparse preservation from content shape or attrs,
promote body/chapter addresses by label, normalize legal content, fold
`MigrationEvent` chains, choose native versus rekeyed histories, or reconstruct
lineage.

The closed result is `MaterializationCompleted`,
`MaterializationWithheld`, or `MaterializationUnavailable`. A partial selected
cut may exist only as a diagnostic/evidence object inside a non-positive
result; it cannot masquerade as a complete legal-state value. Query, account,
coverage, checker, and publication metadata never pollute the legal-state root.
The producer's nominal outcome/account, independent checker result, and
optional checked composition remain distinct.

### 4.12 Assurance and outward claims

A maintained legal expression may be related to a legal/source subject without
becoming that subject's identity or mutation coordinate. The relation is a
separate checked proposition with an exact source subject, expression subject,
scope/checkpoint, complete candidate account, nominal outcome, and history
where it changes. Expression projection consumes established relations one way;
rendered agreement never flows back into source-law state. The first local
owner is the U.S. non-positive-law programme in
[US_NONPOSITIVE_TITLES.md](../jurisdictions/us/spec/US_NONPOSITIVE_TITLES.md#8-maintained-source-law-and-code-expression-contract).
It remains U.S.-local until a UK revised-expression witness proves the same
relation algebra and checker boundary.

Any exact spine proposition may be checked and sealed under the common
contract in §3. Examples include exact compiler-source selection, selected-
source read, compiled occurrence, effective plan, transition, state closure,
lineage result, complete timeline index, and materialization derivation.

There is no universal source/transition/repeal/materialization dossier. Each
proposition retains its specific outcome and account; assurance relates their
exact roots. An internal checker result should not be called a certificate
unless it is covered by a certificate schema and checker contract. Public
claims are separate, exact, and scoped.

## 5. Root, identity, and equality law

Every root states the proposition it commits. At minimum, owners distinguish:

| Root or reference | Question answered |
| --- | --- |
| claim root | What exact question, subject, scope, and profile were asked? |
| outcome root | What exact proposition-specific outcome was produced? |
| account root | How was the declared population dispositioned? |
| producer root | Which declared implementation and execution footing produced it? |
| computation root | Was the same claim answered by the same producer with the same outcome and account? |
| checker-result root | What exact relation did this checker establish? |
| assurance-seal root | What claim/computation/checker population/profile was sealed? |
| retained-artifact root | Which exact encoded bytes and consumer lifecycle were retained? |
| outward-claim root | What exact external statement was evaluated? |
| compiler-source-requirement-set root | Which candidate-neutral compiler-input uses were required? |
| compiler-source-candidate-universe root | Which source revisions were admitted for total evaluation at the exact checkpoint? |
| selected-compiler-source-set root | Which exact revision satisfied each required use and group relation? |
| selected-source-read root | What happened when the exact selected revision and byte commitment were read? |
| legal-state root | What legal value is committed under this state profile? |
| legal-identity-state root | What current identity subjects, lifecycle states, assignments, occupancy, and version heads exist? |
| identity-history root | What checked lineage, lifecycle, assignment, and version-occurrence history exists? |
| history/index root | What producer/output/placement population forms the serving history? |
| legal-expression-relation root | What exact legal/source subject is related to which maintained expression under what kind and scope? |
| selected-state-cut root | Which total locus/candidate outcomes and selected snapshots were frozen before assembly? |
| snapshot-relation root | Which total overlap/composition relations govern the selected fragments? |
| materialized-state root | Which exact request and cut produced this closed legal-state value? |
| materialization-derivation root | How did one query select and assemble its result? |
| expression-projection root | Which legal state, checked relation population, and exact profile produced this maintained expression? |

Default dataclass equality is representation equality only. Semantic code uses
named comparisons such as same claim, same outcome, same account, same
producer, same computation, or same legal state.

All semantic collections state their population, multiplicity, order law, tie
handling, and root construction. Python insertion order is never a legal
ordering rule.

## 6. Promotion, compatibility, and cutover

Frontend-local construction families remain local until two real frontends
demonstrate the same proposition and failure algebra. Core promotion shares
the proven shape, not one frontend's drafting ontology.

Every semantic cutover is vertical:

1. identify the exact proposition and selected family;
2. census all current producers, consumers, roots, projections, and retained
   artifacts;
3. build the new owner observation-only against the real production seam;
4. prove totality, parity where parity is meaningful, strict behavior, and
   independent checks on synthetic and real witnesses;
5. switch the maintained consumer to the new owner;
6. delete the predecessor semantic route in the same change;
7. retain only explicit compatibility projections with named consumers and
   deletion gates.

An identity/root/schema change requires a total old-to-new crosswalk before a
retained consumer migrates. Old roots keep their original meaning. A new
profile or schema may supersede them; it may not reinterpret them in place.

Scaffolds, shadows, observers, and compatibility layers state their subject,
non-authority, stop condition, parity/replacement trigger, and deletion trigger.
Passing a scaffold test proves only the scaffold unless the test drives the
real production owner and consumer seam.

## 7. Serving commitments and nonclaims

The serving history and PIT APIs remain `compile_timelines_ex`,
`ProvisionTimeline`, and `materialize_pit_ex` until an explicit qualified
cutover. This specification does not authorize a history-primary redesign,
public stable provision identifiers, persistence schema, source-currentness
policy, public completeness claim, or institutional/legal-authority claim.

An implementation may land observation-only accounts without changing serving
behavior. File or type presence does not establish qualification. A family is
implemented only when its direct production consumer uses the qualified owner,
the required checks run from that path, and the predecessor semantic route is
deleted or explicitly retained outside the selected family.

## 8. Normative owner links

- Pipeline vocabulary and planes: [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md)
- Mutation and accounting discipline: [DISCIPLINE_GATES.md](DISCIPLINE_GATES.md)
- Apply binding and receipts: [APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md](APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md)
- Process-local admission: [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md)
- Identity and lineage: [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md)
- Materialization: [LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md)
- Existing certificate product: [CERTIFICATE_SCHEMA_V0.md](CERTIFICATE_SCHEMA_V0.md)
- Public schema plane rules: [PUBLIC_SCHEMA_PLANE_REGISTRY.md](PUBLIC_SCHEMA_PLANE_REGISTRY.md)
- Computation/check/seal/retention/reuse lifecycle: [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md)
- Experimental formal-check projection and qualification: [LAWVM_PYTHON_VERIFICATION_EXTENSION.md](LAWVM_PYTHON_VERIFICATION_EXTENSION.md)
- Dependency closure/freshness/incremental reconstruction: [LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md)
- Compiler-source requirements, selection, and exact reads: [LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md)
- Source-compilation plan/unit/program boundary: [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md)
- Base origin and initial-history boundary: [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md)
- Effective-time history planning: [LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md)
- Exact binding, ephemeral admission, and atomic transition: [LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md)
- Current implementation gap: [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md)
