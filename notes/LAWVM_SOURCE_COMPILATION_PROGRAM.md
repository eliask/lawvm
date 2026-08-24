> **Status (2026-08-24):** Current. Kind: Normative source-compilation
> subowner. Authority: source-compilation planning, checked base-origin
> integration, source-unit compilation, whole-work compiled-program assembly,
> contextual dependency evacuation, and the handoff to effective-time planning
> under `LAWVM_SEMANTIC_SPINE.md`.
> Owner: LawVM semantic architecture. Review base:
> `286ef17940b665587373336771363d0e96210977`. Successor: none.

# LawVM source-compilation plan and whole-work program

## 0. Owned boundary

One checked selected compiler-source set and its exact selected-source reads
compile into one checked, plan-ready, immutable whole-work program without
mutating canonical legal state:

```text
checked selected compiler-source set
  -> exact selected-source reads
  -> source-compilation plan
  -> checked base-origin computation
  -> one proposition-specific computation per amendment/standalone source unit
  -> one terminal per source member
  -> source-to-output crosswalk
  -> whole-work compiled-program outcome and complete account
  -> independent checks
  -> effective-time HistoryPlan
  -> exact-prestate binding and transition
```

Compiler-source selection is owned upstream by
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).
This document owns the next semantic boundary before legal-history planning;
it neither chooses sources nor retries selection. It is not a generic compiler
facade. Each frontend owns its source
language, source-plan proposition, source-unit computations, whole-work
program, and account until at least two maintained frontends prove the same
shape.

Only the effective-time plan and downstream exact-state transition can lead to
legal-state mutation. Compiler-relevant source order remains explicit, but it
is not legal effective-time order. A source-order working tree, even when it is
journaled or produces plausible text, is not canonical legal history.

The initial target is command-local and internal. It creates no public schema,
persistent artifact, portable authority, universal frontend context, or
whole-system `compile_work` facade.

## 1. Permanent distinctions

```text
compiler-source requirement and selection
  != selected-source read
  != source-compilation plan

source-compilation plan
  != effective-time HistoryPlan

source unit
  != source member occurrence
  != compiled operation occurrence

base source set
  != checked base origin
  != planner-owned base-history origin

enactment genesis programme
  != imported legal-state snapshot

source-unit compilation
  != whole-work program assembly

compiler-relevant source order
  != intrinsic occurrence identity
  != legal effective-time order

source-compilation dependency
  != legal transition dependency or precedence

source-context dependency
  != exact-prestate target binding

source-derived target claim
  != current target candidate population
  != selected bound target

source-owned lineage claim
  != checked lineage outcome

compiled temporal or applicability claim
  != planner-resolved legal instant or branch membership

compiled program
  != transition result
  != legal history or timeline index
  != materialized legal state

source-order working state
  != compiled program
  != canonical legal state

program value
  != complete program account
  != checked computation
  != retained artifact, facade, service, or public dossier
```

These distinctions remain typed even where a compatibility orchestrator
currently combines them.

## 2. Four proposition owners

### 2.1 Source-compilation plan owner

The source-compilation planner answers:

> Which selected source units are compiled, under which source dependency and
> compilation-order relations, and what is each unit's plan disposition?

It emits one frontend-nominal plan or a typed non-positive outcome and a
complete source-plan account. It neither parses source meaning nor reads legal
state.

### 2.2 Base-origin owner

The base-origin owner answers:

> Which exact initial legal origin follows from the selected base-source roles
> and compartments: an enactment-genesis programme, an imported legal-state
> snapshot, or a typed non-positive outcome?

It is specified by
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md). It neither
pretends enactment is one simultaneous snapshot nor retrojects later amendment
content into original state.

### 2.3 Source-unit compilation owner

Each source-unit compiler answers:

> What did this exact selected amendment, corrigendum, or standalone
> instrument compile into?

Amendment and standalone-instrument computations have nominal outcome and
account types. They may share exact root and population primitives without
being forced into a universal compiler-unit result union.

### 2.4 Whole-work program assembly owner

The assembler answers:

> Which complete plan-ready program follows from the source plan and every
> source-unit computation?

It freezes one frontend-local program value or emits a withheld/unavailable
outcome. It cannot parse source again, bind current targets, execute
operations, or repair missing unit outputs.

The four owners join through exact checked references. There is no giant
`CompileEverythingResult`.

## 3. Exact source-compilation plan

### 3.1 Request and subject

A frontend plan request binds:

```text
exact work reference
exact selected compiler-source-set reference
exact selected-source-read population root
selected source-input population root
base-source role
amendment and standalone source populations
expression/language profile
source-compilation policy and horizon
strictness profile
request root
```

It contains no replay state, mutable/current tree, timeline, PIT query, oracle
result, mutation callback, output sink, or storage location.

The plan subject freezes the exact upstream-selected source-input and read
populations before any positive compilation output is derived. It cannot mean
“the sources that loaded” or “the records that produced operations.” A missing
or malformed selected read is a typed source frontier; the planner cannot
substitute a candidate or reopen selection.

### 3.2 Declared population

The denominator contains:

- every selected base source use in the exact base-source-set population;
- every selected amendment source input;
- selected standalone commencement, expiry, or corrigendum instruments; and
- exact supporting source inputs required by the compilation policy.

Every selected input receives exactly one nominal plan outcome such as:

```text
CompileBaseSource
CompileAmendmentSource
CompileStandaloneSource
ExcludedByCompilationHorizon
ExcludedByExactCompilationPolicy
WithheldBySourceDependency
SourceInputUnavailable
SourcePlanContradicted
```

A unit that produces zero operations may remain a positive plan member when it
produces a base input, temporal/applicability fact, source-owned lineage claim,
or explicit benign non-operative terminal.

### 3.3 Dependency and order relation

The plan owns source-compilation dependencies, for example:

- base source before amendment compilation;
- a selected correction before extraction that depends on it;
- one physical operative formula before member fan-out;
- selected document-chain, wrapper, or definition context before a dependent
  source member; and
- structural-expression source before payload-language projection.

It does not own same-instant legal precedence, retroactive legal execution
order, branch-specific plan membership, or state-dependent target order. Those
belong to `HistoryPlan`.

The dependency relation is a partial order. A deterministic scheduler may
choose any topological execution order consistent with it. Directory,
database, dictionary, acquisition, object-allocation, worker-completion, or
unwitnessed record-list order is never semantic.

Plan and member identity exclude ordinal position. Their roots commit the
work, selected population, policy/profile/horizon, intrinsic member identities,
dependency graph, and every exclusion/withholding disposition.

## 4. Proposition-specific source-unit compilation

### 4.1 Amendment compilation value

A frontend amendment compilation value contains only source-derived program
facts:

```text
source-plan member and selected source-input references
physical formula occurrence population
source-member occurrence population
compiled operation occurrences
standalone temporal-event occurrences
standalone applicability occurrences
source-owned lineage-claim occurrences
contextual-binding requirements
source-group relations
source-to-output crosswalk
amendment-program root
```

It contains no current state, bound live path, occupancy outcome, admission,
write result, receipt, timeline version, PIT result, or oracle agreement.

### 4.2 Base-origin value

A base-origin computation produces either a checked enactment-genesis
programme or a checked imported legal-state snapshot, with exact base-source
roles, compartments, source-to-legal binding, frontiers, and identity
nonclaims. It is not a bare tree or an automatically simultaneous initial
snapshot. Its exact contract is
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md).

The legal-state value remains owned by the legal-state proposition; the base
owner does not redefine its equality. The effective-time planner separately
lowers the checked origin to `PlannedGenesisOrigin` or
`ImportedSnapshotSeed`.

### 4.3 Standalone-instrument compilation values

Standalone commencement, expiry, corrigendum, or applicability instruments
receive their own nominal computations. They do not become fake amendment
operations merely to enter the whole-work program.

### 4.4 Formula/member/output totality

For one amendment:

```text
one physical operative formula occurrence
  -> zero or more intrinsic source-member occurrences
  -> zero or more program outputs per member
```

The account preserves formula-to-member and member-to-output multiplicity,
source-group/order relations, and equal-looking but occurrence-distinct
members. Appending values to unrelated lists is not a crosswalk.

Each declared member receives one proposition-specific terminal. The initial
algebra may distinguish:

```text
CompiledOperationProduced
StandaloneTemporalEventProduced
StandaloneApplicabilityClaimProduced
SourceLineageClaimProduced
MultipleProgramOutputsProduced
BenignNonOperativeMember
UnsupportedSourceConstruction
SourceMemberUnavailable
PayloadCrosswalkUnavailable
TargetClaimUnclosed
ContextualRefinementRequired
SourceMemberContradicted
```

Every positive output has exactly one source-member emission relation unless
it is an explicitly typed derived output whose construction relation names
every input. Multi-output members retain exact multiplicity and semantic order
where the source owns it.

## 5. Whole-work compiled program

### 5.1 Frontend-local first implementation

The first real program remains frontend nominal, for example:

```text
FinlandCompiledProgram
```

It is not immediately generalized into a Core `CompiledLegalProgram`. Shared
promotion waits for a second maintained frontend with materially different
source structure and the same proved proposition.

### 5.2 Program value

A frontend compiled program binds:

```text
work and source-compilation-plan references
checked base-origin computation reference
compiled-operation occurrence population
standalone temporal-event population
standalone applicability population
standalone source-lineage-claim population
contextual-binding requirement population
source-group relations
source-to-program crosswalk
compilation profile
program root
```

This is the complete source-program input to effective-time planning. The planner
does not reconstruct membership from generic findings, raw source, loose side
streams, or compatibility operation lists.

The program root commits the exact value populations and relations. It excludes
source bytes/spans, findings/residuals, producer/checker identity, transition
outcomes, timeline/PIT values, oracle comparisons, cache state, and
retained-artifact identity. Those belong to the account, computation lifecycle,
or downstream propositions.

### 5.3 Outcome algebra

Each frontend owns a closed outcome:

```text
CompiledProgramProduced
ProgramCompilationWithheld
ProgramCompilationUnavailable
```

Produced carries the complete program. A zero-operation, temporal-only,
applicability-only, base-only, or partly benign population can still produce a
valid program when every declared input/member/output is accounted.

Withheld means the subject population is known but a blocking semantic issue
prevents a plan-ready program: unresolved graph-changing context, source-member
ambiguity, unclosed target scope or payload ownership, or contradictory
source-group relations. It carries the complete known frontier and account but
no positive program value.

Unavailable means the exact subject cannot be truthfully constructed: a
required selected input or base value is unavailable, the selected population
cannot be enumerated, the selected-set/read account is absent, or a resource
bound is reached before population closure.

## 6. Complete source-compilation account

The nominal account binds:

```text
exact claim and producer
selected compiler-source-set, selected-read, and source-plan references
checked base-origin computation and account reference
selected source-input population
one checked base-origin computation row
one source-unit compilation row per amendment/standalone plan member
formula and member populations
formula-to-member relations
one terminal per member
source-to-output emission rows
all program output populations
contextual-binding/refinement populations
exclusions, withholding, unavailability, contradictions
findings, residuals, exact coverage
program root or typed non-positive outcome
account root
```

It enforces three conservation laws:

```text
declared source inputs
  == compiled + excluded + withheld + unavailable + contradicted inputs

declared source members
  == positive-emission + benign + unsupported + unresolved
   + refinement-required + unavailable + contradicted members

every program output
  -> exactly one source-member emission
   | one explicit derived-output relation
```

The program value contains the legal-language values required by planning. The
account explains why they exist, what failed to become a value, which members
were excluded or withheld, and which witnesses support them. Neither can
substitute for the other.

## 7. Contextual dependency evacuation

Every source-compiler read of live state, a base IR, an oracle, or a broad
context object receives exactly one explicit disposition.

### 7.1 Immutable source/surface context

Definitions, wrappers, document-chain relations, structural source context,
and normalization tables derived from selected source inputs become exact
immutable `CompilationContextDependency` values or complete populations bound
into the source-compilation claim.

No universal `FrontendContext` bag is introduced. Each dependency names the
source/surface proposition that owns it.

### 7.2 Exact-prestate binding requirement

Questions such as target existence, finite candidate presence, parent
existence, or destination occupancy are not source-compilation facts. The
compiler emits a `ContextualBindingRequirement` carrying:

```text
source occurrence
closed action and source target claim
finite candidate envelope
allowed exact-state predicate
source rule and witness
```

The exact-state binder later selects or rejects a candidate. It cannot change
action, payload, legal instant, plan membership, or source scope.

### 7.3 Bounded pre-plan refinement

State context that could change the compilation graph—converting an action,
changing payload ownership/scope, inferring move/reparent, or altering plan
dependencies—cannot be deferred to ordinary binding.

It produces either a typed withheld outcome or one bounded, non-mutating
pre-plan refinement with finite predeclared alternatives, exact source and
context inputs, a closed allowed transformation family, named policy, and
complete result/account. Generic callbacks and open fixed-point compilers are
forbidden.

### 7.4 Diagnostic/projection or deletion

Oracle-driven correction, rendered-text reconciliation, product evidence, and
legacy compatibility normalization become diagnostic/publication projections
or are deleted. They cannot determine program membership or values.

At mature cutover, source-compilation modules cannot access replay state, tree
mutation, timeline construction, or PIT materialization. A production census
must disposition every former state/context read into one of the four classes
above or leave it explicitly unresolved and blocking.

## 8. Workspace and determinism

A frontend may use a private `ProgramWorkspace` for efficient assembly only
when it is phase-local, non-semantic, non-addressable outside the call, absent
from every identity/root, frozen exactly once, and incapable of legal-state
mutation.

Allowed evolving compiler context is restricted to immutable source symbol
tables, document-chain facts, source-language wrapper values, and references to
earlier compiled-program outputs where the source dependency graph owns the
edge.

Mutable canonical trees, state after-effects, current occupancy, timeline/PIT
values, and oracle-selected trees are forbidden as compiler identity or
meaning.

Parallel source-unit/member compilation is allowed only where the
source-compilation dependency graph proves independence. Results are assembled
by intrinsic source-unit/member identity and declared relations, never worker
completion order. Target complexity is linear in source units, members,
outputs, and declared dependency edges, aside from proposition-specific parser
cost.

## 9. Phase handoffs

### 9.1 Source-use handoff

The source compiler consumes the exact selected source inputs and account. It
never reopens a path, URL, archive locator, database row, or fallback source
after selection. A parser failure becomes a typed source-unit/member terminal;
the fact that another source parses successfully does not select it.

For the first Finland amendment family, the handoff is one nominal immutable
compiler input bound to the selected-source reference, selected-read value,
owned digest-verified bytes, language/expression/media profile, and compiler
policy. Physical-provider attempts remain in the separate read account. Every
positive selected requirement is conserved as exact compiler consumption or a
typed read/compilation frontier; the compiler cannot independently reread or
silently leave the selection unused.

### 9.2 Effective-time planning handoff

`HistoryPlan` consumes the checked whole-work program plus exact account
reference. It owns legal effective instants, applicability/branch membership,
same-moment precedence, dependency, conflict, and withholding. It may not
recompile source, change program membership, drop non-positive account rows, or
treat source compilation order as legal order.

The detailed contract is
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md).
In particular, its conservative planning envelope is not an exact current
candidate population, and its knowledge checkpoint is not a legal instant.

### 9.3 Binding and transition handoff

The binder consumes compiled occurrences and contextual-binding requirements
under the plan's finite envelope and exact immediate prestate. The transition
consumes only the plan-bound, exactly bound, process-locally admitted attempt.
Neither phase reconstructs action, payload, target scope, date, or membership
from compatibility objects or source text.

### 9.4 Serving-history compatibility handoff

Until target planning/history owners cut over, a narrow adapter may project
checked program populations into incumbent `compile_timelines_ex` inputs. The
adapter preserves operations, temporal/applicability facts, supported
lineage/migration claims, base input, non-positive source/member rows, and
crosswalks. It does not acquire semantic compilation or planning authority.

## 10. Independent checking

Four distinct trust cuts are required.

The source-plan checker independently verifies selected-set/read correspondence,
complete source-input denominator, every unit disposition, source dependency
edges/order, absence of legal-state/effective-time semantics, roots, and counts.
It does not parse source meaning.

The base-origin checkers verify the exact base-source set, total
source-to-legal elaboration, mode-appropriate legal-contribution/imported-state
closure, and the nominal enactment-genesis or imported-snapshot proposition
under [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md). They do not call
amendment compilation, chapter seeding, timeline construction, materialization,
or the oracle.

Each selected source-unit family has a nominal checker. For the initial Finland
whole-section Replace family, it independently verifies source revision/use,
selected-read and immutable compiler-input binding, physical formula
occurrence, complete member population, formula/member
fan-out, intrinsic identities, closed Replace values, target/temporal/
applicability claims, terminals, and source-to-output crosswalk. It does not
call the producer parser/normalizer, binder, transition, timeline, PIT, or
oracle.

The program-assembly checker independently verifies that the checked base
origin is exact, that every positive amendment/standalone unit contributes
exactly its owned outputs, none is missing/duplicated, every output has one
source relation, blocking unit/member outcomes prevent positive program
production, all roots recompute, and no live state/admission/receipt/history/
publication fact entered the program.

Each checker emits a nominal pass, contradiction, or unavailable outcome. A
required contradiction/unavailability prevents a checked program but never
erases the producer's diagnostic computation.

## 11. Initial vertical and cutover

The first qualifying family is Finland whole-section Replace using:

```text
primary:     2026/87 -> 2023/127, source sections 3 and 4
replication: 2026/100 -> 2024/716, source section 1
```

The first vertical is deliberately narrower than a whole-work carrier:

```text
exact selected amendment source
  -> exact selected-read value and immutable compiler input
  -> one physical formula occurrence
  -> complete intrinsic member population
  -> exact compiled Replace occurrences or member terminals
  -> nominal amendment compilation and account
  -> independent source-unit check
  -> existing selected-family transition consumer
```

The direct consumer cutover deletes, in the same family wave, selected-family
`ResolvedOp`/`AmendmentOp` reconstruction, `PhaseResult` semantic reach-back,
duplicate action/payload/target reconstruction, raw-source fallbacks after
compilation, and adapter-only tests. A new semantic carrier without deletion
is observation scaffolding, not cutover.

An observation-only exact base-source-set computation and a shadow qualified
genesis programme may proceed without claiming this amendment vertical or the
whole-work program serves. Before a direct whole-work consumer, however, the
program must bind the checked base-origin computation described by
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md), and the selected
family must delete peer `StatuteContext.base_ir` semantics and raw source
fallbacks in the same wave.

These are two different first consumers: the selected whole-section Replace
vertical remains the first direct amendment-transition consumer, while the
first maintained consumer of a checked base origin is the frontend-local
whole-work program assembly. Neither milestone implies that the other, the
planner, or incumbent history already serves.

Only after those direct-family boundaries serve may Finland add the complete
source plan and whole-work program assembly, project checked populations and
the exact base-history origin into the incumbent timeline/history compiler
input, evacuate contextual state reads, and make the maintained effective-time
planner consume the program directly.

For each migrated family, the source-order fold stops applying that family to
a peer legal-state tree. Genuine frontend context survives only as the
smallest exact source dependency or bounded refinement—not as canonical
history.

Core promotion waits for a second real frontend and an explicit comparison of
source-plan propositions, source-unit/member totality, output populations,
crosswalks, context-requirement split, and whole-program accounts.

## 12. Current predecessor disposition

At the review base:

- `ReplayPlan` combines parent/replay profile, `StatuteContext`,
  `initial_state: ReplayState`, mutable-shaped amendment records, source
  correction facts, oracle context, and expression projections. It is a typed
  compatibility replay plan, not the target source-compilation plan;
- `StatuteContext` mixes metadata/body source bytes, normalized `base_ir`,
  source observations/facts, success-shaped metadata defaults, open ingest
  metadata, work binding, attachments, and physical occurrences. `ReplayPlan`
  immediately wraps `ctx.base_ir` as `initial_state`;
- `seed_missing_chapters` reads later amendment sources and inserts their
  chapter payloads into that initial replay state before the amendment fold.
  This remains a compatibility repair, not original enactment genesis;
- `replay_xml` acquires/selects sources, prepares base and amendment context,
  drives a source-order parse/normalize/compile/apply fold, assembles timeline
  and PIT products, and emits many terminal projections. It remains the Finland
  compatibility orchestrator;
- `ProcessFrontendNormalizationContext` passes live `state` and `base_ir` into
  source-model normalization/compilation. No complete production census yet
  classifies those reads as source context, binding requirement, bounded
  refinement, projection/deletion, or unresolved;
- `process_muutoslaki` constructs the selected-family member-effect population
  and can check/seal/consume its structural Replace transition before the
  remaining compatibility compilation/product path completes. This is a useful
  direct-family seed, not a separated source-unit computation;
- `FinlandAmendmentMemberEffectPopulation` owns a total intrinsic member
  population and closed Replace values/terminals for the selected formula
  family. It lacks the target source-unit claim/outcome/account/check and
  whole-program crosswalk;
- `FiSourceCompilationProduct` only binds production-ordered
  `StageResult[list[ResolvedOp]]` records to amendment ids. It has no complete
  selected source-input denominator, source plan, formula/member conservation,
  nominal whole-work outcome, or program checker;
- `ReplayProducts.canonical_op_stage` aggregates compatibility canonical-op
  accounts, while temporal, migration, source-effect, relation, and lifecycle
  streams remain separate fields or `PhaseResult` side streams; and
- no checked Finland base-origin computation, `FinlandSourceCompilationPlan`,
  nominal source-unit compilation, complete `FinlandCompiledProgram`,
  independent program checker, or direct maintained `HistoryPlan` consumer
  exists.

Useful typed request boundaries, selected-source witnesses, physical formula
and member populations, exact Replace values, canonical-op decline accounting,
private signal buffers, and direct-family transition checks should be retained
through vertical replacement. Production order, live replay state, loose side
streams, `ResolvedOp` values, and replay product aggregates are predecessors,
not the target program identity.

## 13. Qualification matrix

Qualification includes at least:

- transport/acquisition reorder with unchanged dependency graph preserves
  plan/program roots;
- a declared source-dependency change changes the source-plan root;
- retroactive dates remain compiled claims while `HistoryPlan` alone decides
  legal order;
- adding/removing/duplicating a selected source input is explicitly accounted;
- equal-looking duplicate members remain distinct occurrences;
- changing one shared formula invalidates all dependent members;
- changing one member payload changes only that occurrence where dependencies
  permit;
- missing or duplicate live targets do not change the compiled program and do
  change later binding outcomes;
- poisoning replay state, mutation functions, timeline, or PIT after source
  closure does not affect source compilation;
- parser failure cannot open an alternate source;
- a base source gap cannot become legal absence or be filled by retrojecting a
  later amendment payload;
- differentiated enactment commencement cannot collapse into one
  undifferentiated base seed;
- oracle agreement cannot change the program;
- zero-operation temporal-only and benign units retain positive/benign typed
  outcomes;
- graph-changing state context withholds or enters bounded refinement;
- hash seed, worker order, sink presence, and observer failure cannot change
  program/account roots;
- missing/duplicated output crosswalk rows fail the checker;
- live state, bound paths, admission, receipts, timelines, or PIT values fail
  program construction/checking;
- resource exhaustion yields a complete withheld/unavailable account, never a
  smaller clean program; and
- a compatibility history adapter dropping any positive or non-positive row
  fails parity.

## 14. Reuse and persistence

The initial vertical uses command-local immutable computations. Source-unit or
whole-program reuse is considered only after the relevant claim identities,
intrinsic member identities, stage-owned dependency closure, complete accounts,
independent checks, and cold/full-account parity are serving under
[LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md).

This contract introduces no cache, codec, artifact store, retained consumer,
or persistence schema.

## 15. Nonclaims

This contract does not authorize:

- a serving history or materialization cutover;
- a cutover from the incumbent timeline/history architecture to a state-
  history-primary architecture;
- source compilation to mutate canonical state;
- source order as legal effective-time order;
- treating enactment source as one automatically in-force snapshot;
- treating an imported snapshot as proof of original enactment or prehistory;
- copying future amendment content into original base genesis;
- target binding to change action, payload, date, scope, or membership;
- a generic frontend context, compiler facade, or universal runtime result;
- immediate Core promotion of frontend source-language carriers;
- replay/source-program persistence or public schema;
- a portable execution/replay permit; or
- compatibility for unretained internal compiler objects.

## 16. Normative owner links

- Overall phase-owner spine:
  [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md)
- Compiler-source requirements, selection, and exact reads:
  [LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md)
- Exact base origin and initial history:
  [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md)
- Common computation and checking lifecycle:
  [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md)
- Dependency closure and incremental reuse:
  [LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md)
- Effective-time planning, binding, and transition owners:
  [LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md)
  and
  [LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md)
- Process-local mutation admission:
  [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md)
- Current implementation status:
  [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md)
