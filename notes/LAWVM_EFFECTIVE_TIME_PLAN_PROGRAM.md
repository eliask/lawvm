> **Status (2026-08-24):** Current. Kind: Normative effective-time-planning
> subowner. Authority: legal-history domain, knowledge checkpoint, plan
> membership, legal moments, planning envelopes, waves, relations, grouping,
> withholding, plan accounts, and checking under `LAWVM_SEMANTIC_SPINE.md`.
> Owner: LawVM semantic architecture. Review base:
> `655bb4d578b5e7b0f9062ffc0a9f8a33a1d7539a`. Successor: none.

# LawVM effective-time history plan

## 0. Owned proposition

The effective-time planner answers one question before any live-state target
binding or mutation:

> Given one checked whole-work program, one checked base origin, one exact
> legal-history domain, one knowledge checkpoint, and closed planning
> policies, what complete legal-history plan follows, or why can no such plan
> be produced?

The nominal computation has exactly one outcome:

```text
EffectiveTimePlanProduced
EffectiveTimePlanWithheld
EffectiveTimePlanUnavailable
EffectiveTimePlanContradicted
```

Only `EffectiveTimePlanProduced` contains an executable `HistoryPlan`. Every
outcome carries a complete plan account. A smaller clean plan obtained by
dismissing an unresolved member is forbidden.

“Executable” means that the later binder/transition lane may consume the plan;
it does not mean the plan is a permit. `HistoryPlan` and every plan-rooted
carrier contain no `replay_authorized`, `execution_authorized`, `serving`,
`canonical`, admission, cache-currentness, or publication-authority field.
Planning does not grant mutation, serving, retention, reuse, or legal
authority. The incumbent fixed-false `replay_authorized` observation field is
predecessor residue and is deleted with that projection rather than promoted.

This owner is the semantic boundary between the checked source-compilation
program and exact-prestate binding. It owns legal-history membership and
ordering, but it neither compiles source meaning nor reads evolving legal
state.

## 1. Permanent distinctions

```text
source-compilation order
  != legal effective-time order

compiled temporal claim
  != resolved legal moment

legal moment
  != knowledge checkpoint
  != publication or observation time

publication
  != enactment
  != activation or commencement
  != expiry or cessation

planning knowledge_as_of
  != viewer calendar_as_of

actual enacted history domain
  != scenario history domain
  != legislative-process viewer lane

wave co-membership
  != legal precedence
  != target dependency
  != source coupling
  != required single admission
  != required atomic commit
  != deterministic execution linearization

planning binding envelope
  != exact immediate-prestate candidate population
  != selected target

source-owned lineage claim
  != plan-bound lineage attempt
  != checked migration or identity relation

plan-bound member reference
  != intrinsic compiled occurrence identity
  != transition identity
  != provision identity

checked contribution
  != executable transition attempt

plan computation
  != checked plan
  != transition result
  != history head
  != retained artifact
```

No compatibility carrier may collapse these distinctions because the current
timeline loop happens to combine them.

## 2. Exact request and subject

An `EffectiveTimePlanRequest` binds:

```text
checked whole-work program reference and account root
checked base-origin reference and origin-mode root
exact work and authentic-expression references
exact history-domain reference
planning knowledge checkpoint
temporal-resolution policy
branch/applicability policy
conflict and withholding policy
planning-envelope policy
group/atomicity-support profile
strictness profile
complete checked-contribution population or explicit empty population
request root
```

The immutable `EffectiveTimePlanSubject` additionally closes every referenced
population and relation before planning begins. The request may contain no
mutable tree, `TimelineMapWorkspace`, target resolver, mutation callback,
timeline lookup, materializer, oracle, output sink, filesystem handle, or
provider callback.

The subject is created from a checked whole-work program. Loose
`LegalOperation`, `ResolvedOp`, `PhaseResult`, or successfully parsed-member
lists are compatibility inputs, not the target subject. A program frontier
cannot become a smaller planning population.

## 3. History domain and knowledge time

### 3.1 Actual enacted history

`ActualEnactedHistoryDomain` is a finite, exact population of source/program
occurrences eligible to describe actual law under the selected authority and
applicability profile. Draft, proposal, withdrawn, rejected, and scenario-only
occurrences receive explicit non-member dispositions. Enactment alone does
not prove commencement.

Missing provenance or an unresolved authority/applicability fact is not
silently interpreted as actual enacted membership. The relevant member is
withheld, unavailable, or contradicted according to the closed policy.

### 3.2 Scenario history

`ScenarioHistoryDomain` is an explicitly labelled counterfactual domain. It
binds one exact inherited actual-domain population plus a total scenario
composition account:

```text
inherited unchanged
replaced by scenario occurrence
superseded in scenario
scenario-only addition
excluded from scenario
conflicting or unresolved
```

Inheritance is never implicit. A scenario plan cannot feed actual history,
reuse an actual-history assurance badge, or become actual because a proposal
was later enacted. Legislative-process events may be projected beside either
plan but remain a distinct viewer/process lane.

### 3.3 Knowledge checkpoint

`PlanningKnowledgeCheckpoint` fixes which source facts, temporal resolutions,
and authority facts were available to this computation. Later observation
creates a new plan computation; it does not mutate the earlier plan.

A legal instant locates an event in the planned history. The checkpoint
qualifies what the planner could know. Equal plans at two checkpoints may
therefore retain distinct computation identities and accounts.

## 4. Legal-time algebra

Each temporal rule and each resolution has an intrinsic reference. Joining a
resolution to a rule by tuple position, list order, source-stamp order, or
string similarity is forbidden.

The closed temporal result for one member distinguishes at least:

```text
ExactLegalMoment
ExactLegalInterval
RelativeMomentResolved
PendingCondition
PendingExternalInstrument
CertifiedUntriggeredAtCheckpoint
SupersededBeforeActivation
TemporalAmbiguity
TemporalUnavailable
TemporalContradiction
```

`CertifiedUntriggeredAtCheckpoint` is scoped to its checkpoint and is not a
timeless negative. An unresolved condition receives no guessed date. Query
time may select committed temporal facts but may not reconstruct them from
source text or a fallback source stamp.

The base origin is admitted as exactly one of:

```text
PlannedGenesisOrigin
ImportedSnapshotSeed
```

For genesis, the planner owns genesis members, activation waves, and their
legal moments. For an imported snapshot, it binds the exact state/horizon as
the declared initial head and does not invent earlier history.

## 5. Complete plan population

The subject freezes every plan-eligible species before disposition:

- genesis occurrences where the base mode is enactment genesis;
- executable compiled-operation occurrences;
- standalone temporal occurrences and rule-resolution relations;
- applicability and authority-profile claims;
- source-owned lineage claims as plan-bound lineage attempts;
- group and source-coupling claims;
- declared planning dependencies and precedence claims; and
- checked state/history contributions, or an exact empty contribution
  population.

Every occurrence receives exactly one terminal row. The minimum member
partition is:

```text
included executable attempt
included checked contribution
excluded outside exact history domain
excluded by closed applicability policy
withheld locally
withheld transitively
conflicting
unsupported required atomicity
unresolved
unavailable
contradicted
```

Equal-looking and repeated objects preserve multiplicity through intrinsic
occurrence references. Plan coordinates may join rows inside this plan but
are not intrinsic identity.

### 5.1 Contribution substitution law

A checked contribution is a separately checked legal-state/history result
that can substitute for execution only under an exact subject join. For every
semantic transition subject in a plan:

```text
executable attempt XOR checked contribution
```

Both rails present is contradiction; neither rail present when the subject is
required is unavailability. Contributions are frozen before planning. They
cannot be appended after membership closure or reminted as operations.

## 6. Planning binding envelope

For an executable attempt, the planner may commit a
`PlanningBindingEnvelope` containing:

```text
source target claim reference
finite legal-address/topology domain
conservative read region
conservative write region
conservative lineage/assignment/negative-state regions
allowed target kinds
cardinality requirements
required occupancy and identity predicates
bounded source-owned alternatives
graph-equivalence class
envelope root
```

The envelope constrains all lawful later binding results. It is not a list of
currently matching nodes and selects no exact target. It may conservatively
overlap another envelope; uncertainty becomes a conflict or withholding
relation rather than a live-state lookup.

The exact-prestate binder later enumerates the complete candidate population
from the exact immediate `LegalStateValue` within this envelope. It may refine
the location but may not change action, payload, legal moment, branch,
dependencies, grouping, or the envelope's graph-equivalence class.

If no finite conservative envelope can bound the legal target claim, the
member is non-positive. The planner may not read the current timeline or
search wider until something matches.

## 7. Relations, waves, and groups

### 7.1 Relation species

The planner closes separate relation populations for:

```text
legal predecessor
explicit legal precedence
target/read-write dependency
conservative conflict
source coupling
same-wave co-membership
required single admission
required atomic commit
```

One relation may support another only through a typed derivation row. Sharing
a date does not imply atomicity. Sharing a source instrument does not by
itself prove legal precedence or all-or-nothing commit.

### 7.2 Waves and partial order

A `HistoryPlanWave` contains the members at one resolved legal moment and the
closed partial order among them. Incompatible members without a proved order
remain conflicting. Cycles, missing required predecessors, and ambiguous
producer relations are typed plan failures.

The planner owns the partial order, not one arbitrary total sequence. A
deterministic topological linearization is an executable projection. Its tie
breaker cannot become legal precedence and must preserve the same result for
every permitted linear extension where independence is claimed.

### 7.3 Atomicity

`RequiredSingleAdmission` and `RequiredAtomicCommit` are explicit group
properties. If the selected transition kernel cannot prove the required
rollback and consequence closure, the group is withheld as unsupported.
Per-member success may not be reported for a legally atomic group.

## 8. Plan value, account, and commitments

A produced `HistoryPlan` contains:

```text
exact subject reference
exact initial-history origin
complete plan-member population
plan-bound executable and contribution references
complete relation population
waves and partial orders
deterministic executable linearizations
planning binding envelopes
group and atomicity requirements
plan value root
```

The `EffectiveTimePlanAccount` separately contains every input and terminal,
including excluded, withheld, conflicting, unavailable, and contradicted
rows, together with population, relation, wave, conservation, and derivation
crosswalks.

Keep these roots distinct:

```text
history-domain root
knowledge-checkpoint root
subject root
member-population root
relation-population root
wave roots
plan value root
account root
computation root
check root
qualified history head root
retained artifact root
```

Changing diagnostics or storage does not change the plan value. Changing the
history domain, checkpoint-qualified temporal facts, policy, envelope, wave,
or relation does.

## 9. Independent checking

The independent checker receives the immutable subject, nominal computation,
and account. It reconstructs without invoking the planner:

- the complete declared member and relation populations;
- one terminal per member and relation;
- history-domain and checkpoint joins;
- temporal rule-resolution joins by intrinsic reference;
- contribution substitution;
- envelope closure and required fields;
- dependency propagation, cycle closure, conflicts, and group requirements;
- wave membership, partial-order validity, and linearization conformance;
- conservation equations; and
- every semantic and account root.

Checker independence is claim-relative. The first checker may establish
structural/account correctness while temporal or branch decisions remain
producer-owned; its result must say so. It cannot call the planner, timeline
compiler, target binder, transition executor, workspace, PIT materializer, or
oracle. A coherently rehashed wrong plan must fail an independently
reconstructed proposition, not merely pass field validation.

Checker unavailable is not pass. A positive serving consumer accepts only the
checked wrapper required by its profile.

## 10. Current predecessor and migration

The incumbent prewrite decision is owned by private `IncumbentPrewritePlan`
in `core.timeline_plan`. It retains the original operation/event population,
authority exclusions, admitted temporal decisions, dependency dispositions,
producer commitments and actual execution order. `compile_timelines` captures
preseed touched-envelope observations and postseed presence/normalized-address
facts at their existing cuts; the planner consumes those finite facts. The
mutation loop and execution/history accounts consume the same plan directly.
The former `_TimelineExecutionSelection` and diagnostic-order fallback are
retired. `include_plan`/`plan_out` request a one-way legacy
`TimelineCompilationPlan` projection; its failure or changed presentation does
not change execution. The default path does not build that observation graph.

This is incumbent compatibility extraction, not the complete target contract.
Planning still depends on observations of seeded workspace state and does not
consume a checked whole-work program, exact history domain, knowledge
checkpoint, complete relation algebra, nominal target computation, or
independent semantic check. The all-original and authority-admitted temporal
accounts remain distinct. The extraction does not qualify a checked base,
origin, programme or legal-state result.

Migration remains in place and consumer-first; steps 1–5 are the incumbent
extraction, and steps 6–8 remain target work:

1. Census every embedded planning read, member disposition, relation, and
   consumer at the then-current head.
2. Extract the actual-enacted fixed-date incumbent program into one private
   nominal plan computation inside `compile_timelines`.
3. Make the unchanged mutation loop consume that plan directly.
4. In the same change, delete `_TimelineExecutionSelection` and the duplicate
   accepted/withheld/excluded and ordering construction it owned.
5. Project the legacy `TimelineCompilationPlan` one way from the real plan.
   Observer failure must not alter execution.
6. Migrate diagnostic consumers, then delete `include_plan`, `plan_out`, and
   duplicate observation-specific identity/account builders at consumer zero.
7. Replace seeded-workspace semantic reads with immutable base references,
   conservative envelopes, exact source/program predecessor relations, and
   later exact binding. Install the capability firewall.
8. Add exact actual-domain/checkpoint ownership, then bounded temporal,
   checked-base, whole-work-program, relation/atomicity, contribution, and
   scenario families with same-wave predecessor deletion.

There is never a `plan_v2`, a runtime parity selector, or two serving planners.
The maintained compiler is changed in place.

## 11. First production vertical

The first vertical is the current actual-enacted, fixed-date, ordinary
structural-operation program:

```text
actual enacted history domain
incumbent closed-input compatibility projection
checked whole-work program NOT_COMPUTED
checked base origin NOT_COMPUTED
exact fixed dates and already-selected typed temporal events
ordinary non-lineage structural occurrences
current closed applicability dimensions
empty contribution population
no required atomic groups
unchanged incumbent transition loop and timeline output
```

Its initial extraction uses an explicitly transitional `B_COMPATIBLE`
profile. That profile records checked whole-work program and checked base
origin as `NOT_COMPUTED`; it consumes the incumbent closed inputs and proves
parity only. It is not `EffectiveTimePlanProduced`, a checked target plan, or
a “checked-base-compatible” authority claim. The target profile replaces
those `NOT_COMPUTED` fields with exact checked references and deletes the
transitional input reconstruction in the same family cutover.

It must cover a singleton, a same-date proved dependency or disjoint pair, a
same-date conflict, an empty/base-only case, and an event-only or all-excluded
case through the real production route. Off/on parity covers final timelines,
all issues and member dispositions, event behavior, version order and fields,
version-index accounts, PIT results and tombstones, relevant roots, and
failure behavior.

The vertical does not change target binding, operation meaning, output
identity, lineage, contributions, materialization, public schema, persistence,
or the choice between timeline-index-primary and state-history-primary
serving history.

## 12. Qualification and falsifiers

Qualification includes empty, base-only, repeated-equal, event-only,
excluded-only, locally withheld, globally blocked, fixed/relative/pending/
superseded temporal, actual/scenario, dependency/cycle, envelope-overlap,
unsupported-atomicity, contribution-substitution, reorder, cache, hash-seed,
and checker-tampering cases.

At least one real input for each blocking family must traverse the source or
program preparation, real plan producer, real consumer, typed non-positive
result, and visible account. Constructing a bad dataclass alone is not guard
liveness.

Stop and narrow the model if:

- a required family cannot be planned without evolving-state reads and no
  finite envelope or explicit refinement relation can replace them;
- exact binding must lawfully change action, legal moment, branch,
  dependencies, or group semantics;
- temporal rule identity depends on tuple position;
- actual/scenario composition requires text similarity;
- multiple incompatible same-wave orders remain valid only because of Python
  order;
- required atomicity cannot be represented honestly;
- plan equality requires workspace, diagnostic, evidence-order, or output
  facts; or
- plan-member identity requires knowing its transition or timeline outcome.

Do not build a generic planner framework, solver service, constraint DSL,
plugin registry, durable plan store, or second compiler chiefly to validate
this contract. The first serving extraction should be smaller than the
embedded predecessor after deletion.

## 13. Adjacent owners and nonclaims

- Compiler-source selection and exact reads:
  [LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md)
- Whole-work source compilation:
  [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md)
- Base origin: [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md)
- Binding, admission, and transition:
  [LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md)
- Legal-state value:
  [LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md)
- Identity and lineage: [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md)
- Legal negative state:
  [LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md)
- Timeline/PIT output:
  [LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md)
- Computation/check lifecycle:
  [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md)

This document introduces no implementation, serving cutover, legal-state
mutation, public schema, persistence, cache, portable authority, scenario
publication, or institutional/legal-authority claim. `compile_timelines_ex`,
`ProvisionTimeline`, and `materialize_pit_ex` remain serving until a qualified
in-place cutover explicitly changes that fact.
