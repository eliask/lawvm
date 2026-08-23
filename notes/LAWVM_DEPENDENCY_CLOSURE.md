> **Status (2026-08-23):** Current. Kind: Normative dependency-closure and
> incremental-reconstruction subowner. Authority: semantic dependency,
> present-time freshness, checked reuse, invalidation, and current-population
> reconstruction under `LAWVM_COMPUTATION_LIFECYCLE.md`. Owner: LawVM semantic
> architecture. Review base:
> `286ef17940b665587373336771363d0e96210977`. Successor: none.

# LawVM dependency closure and incremental reconstruction

## 0. Owned proposition

Reuse is a new current proposition, not a property of an old artifact:

```text
current exact computation request
  -> current stage-owned dependency contract
  -> current dependency closure account
  -> current freshness evaluation
  -> exact prior/current comparison
  -> checked reuse, recomputation, or a typed blocked terminal
```

For a current computation population, the owner additionally accounts for:

```text
every current unit
  -> exact reuse | recompute | compute new | withhold | unavailable

every prior unit not in the current population
  -> removed-prior-unit row

all current and removed rows
  -> freshly rebuilt aggregate account and root
```

A cache key is not dependency proof. Equal primary values are not reuse proof.
Artifact integrity is not semantic reusability. Reuse does not grant execution
authority, transition admission, publication authority, or current serving
status. Each use is admitted only after reconstructing the complete dependency
account for the exact request being made now.

The safety posture is asymmetric: over-invalidation wastes computation;
under-invalidation can silently return the wrong legal answer. An unowned or
unresolved dependency therefore blocks reuse. Where affected fanout has not
been proved, the conservative unit of invalidation is the whole stage.

This document specifies the target contract. It does not claim a persistent
cache, an incremental history compiler, or a serving cutover exists.

## 1. Permanent distinctions

The following objects remain distinct even if a current compatibility class
combines some of their fields:

```text
semantic claim dependency
  != present-time freshness obligation
  != mechanical artifact dependency

declared dependency contract
  != reconstructed dependency closure
  != qualified completeness theorem

dependency closure account
  != retained artifact manifest
  != artifact integrity result

historically valid computation
  != currently eligible computation
  != currently served computation

same primary value
  != same outcome
  != same complete computation

lookup-key match
  != artifact decode success
  != checked reuse admission

checked reuse
  != phase-local transition admission
  != mutation authority

incremental reconstruction plan
  != legal effective-time plan
  != legal precedence decision
  != state-history architecture

computation dependency graph
  != legal dependency or precedence graph

source-compilation dependency graph
  != effective-time HistoryPlan dependency/precedence graph
```

No identifier, boolean, or status string crosses one of these boundaries by
implication. The exact typed relation is recorded instead.

## 2. Three dependency classes

### 2.1 Semantic claim dependencies

Semantic dependencies answer:

> Which exact inputs make this the computation that was requested?

Examples include exact compiler-source requirement/selected-set/read roots, a
declared member-population root,
policy/profile bindings, predecessor computation roots, an exact legal-state
subject, and a proposition-specific rule-set root. They participate in claim
identity and exact prior/current comparison.

Each semantic role is owned by the stage proposition. There is no universal
dependency ontology or global enum. A shared primitive may encode a closed
role/value pair, but it cannot decide which roles make a stage complete.

### 2.2 Present-time freshness obligations

Freshness answers:

> Which facts must be asked again now before an old computation can answer the
> current request?

A freshness obligation names its current query, owner, expected response
algebra, and evidence root. It is not a cached `fresh: bool`, an old live-head
string, or a promise that the provider probably has not changed.

Examples include re-enumerating a provider's current manifestations, comparing
a historical selected compiler-source set with a new exact checkpoint and
universe anchor, confirming an external registry state, and re-establishing the
current member universe whose completeness makes absence or uniqueness
meaningful. Source-set currentness may invalidate reuse or require a new
selection computation for a new claim; it never rewrites the historical
selected set or substitutes a source inside compilation.

Historical validity is monotone evidence about what was computed then.
Current eligibility is a new result evaluated for this request. A failed or
unavailable freshness query does not corrupt the historical computation; it
blocks using that computation as a current answer.

### 2.3 Mechanical artifact dependencies

Mechanical dependencies answer whether retained bytes can be found, decoded,
and trusted as the bytes that were written. They include codec and manifest
versions, byte length and digest, storage lifecycle, implementation lifecycle,
and corruption outcomes.

These facts belong to retention and storage boundaries. They do not make a
semantic dependency true, establish currentness, or authorize reuse. An
artifact lookup key is an optimization for finding a candidate. The reuse
owner reconstructs the current dependency account after lookup.

Request- or process-local exact reuse may exist without a retained artifact.
Persistent storage remains consumer-gated under the computation-lifecycle
contract.

## 3. Stage-owned closed dependency contract

Each reusable proposition declares one nominal dependency contract. The
contract fixes:

- its identifier and recipe version;
- its exact request and subject types;
- every required semantic dependency role;
- every current freshness obligation;
- the terminal algebra for binding each requirement;
- canonical ordering, multiplicity, and root laws;
- the comparison policy allowed for each role;
- the affected-unit and invalidation relation, if narrower than the whole
  stage;
- the complete-population obligations used by negative claims; and
- the checker and qualification profile.

Unknown roles, duplicate singleton roles, missing required roles, or
unexpected multiplicity block closure. A declaration over a closed list of
strings proves only that a role map is complete relative to that declaration.
It does not prove that the declaration includes every semantic input used by
the implementation.

The initial requirement algebra contains three proposition roles:

```text
ExactValueRequirement
  one exact subject/value root is required

CompletePopulationRequirement
  an enumerated population and one terminal per member are required

FreshnessObligationRequirement
  a named current query must be evaluated for this request
```

`CompletePopulationRequirement` is required whenever a conclusion depends on
negative space: absence, uniqueness, no conflict, zero candidates, an empty
set, or “all members agree.” Recording only the selected or positive member is
not a complete dependency account for those claims.

## 4. Dependency closure account

The closure builder consumes the exact current request and stage contract. It
emits a nominal `DependencyClosureAccount` containing:

```text
claim root and contract root
request and subject roots
one requirement row per declared occurrence
one terminal per requirement row
freshness-query outcomes and witnesses
findings, residuals, and coverage
closure disposition
dependency closure root
```

Each requirement receives exactly one closed terminal:

```text
DependencyBound
DependencyUnavailable
DependencyUnresolved
DependencyContradicted
```

The stage may refine these into proposition-specific variants. It may not
collapse unavailable, unresolved, and contradicted into missing data or a
false boolean.

Closure is complete only when the contract denominator is present, every row
has one terminal, every required exact value is bound, every complete
population is enumerated and accounted, and every current freshness obligation
has a usable current outcome. Otherwise the account remains a valid blocked
account, not a silently incomplete successful one.

The account root commits the contract, request, ordered requirement rows,
terminals, coverage, findings, and residuals. It is independent of storage
location, cache warmth, worker order, and wall-clock telemetry.

## 5. Contract qualification

A syntactically closed declaration is not a completeness theorem. Before a
stage may rely on exact reuse, its dependency contract is qualified against
the production computation route.

Qualification requires:

1. explicit request inputs and no load-bearing ambient state;
2. no hidden callback, import, locale, clock, environment, process, filesystem,
   network, or global-registry input outside the declared boundary;
3. an import/capability firewall appropriate to the stage;
4. perturbation of every declared semantic dependency and freshness outcome;
5. omitted-neighbour and negative-space falsifiers for complete populations;
6. parity against a full cold reference computation;
7. a production-route guard-liveness test proving that a changed or unknown
   dependency prevents reuse; and
8. a maintained consumer whose correctness depends on the contract.

The checker must be independent of the semantic decision implementation it is
checking. Sharing nominal carriers, canonical codecs, root primitives, and the
published contract is permitted only when the qualification profile declares
it.

Qualification applies to one proposition, producer boundary, comparison
policy, and reuse unit. It cannot be inherited merely because another stage
uses the same carrier or storage implementation.

## 6. Current freshness evaluation

Every reuse request evaluates its freshness obligations anew:

```text
current request
  -> enumerate required current queries
  -> evaluate each through its named owner
  -> bind current outcomes into the closure account
```

An old freshness outcome is historical evidence only. It cannot be copied into
the new account as current authority. If a provider is unavailable or the
current universe cannot be enumerated, the terminal records that fact and
reuse is blocked for claims that require it.

Freshness owners return typed outcomes with their own witnesses and roots.
They do not mutate the prior computation or smuggle a provider assertion onto
the legal-state plane. Overlay/provider evidence remains outside the
deterministic spine unless a proposition-specific admission step validates it.

## 7. Exact prior/current comparison

The comparison owner consumes a checked prior computation, its retained or
process-local footing, and the complete current dependency account. It returns
one nominal decision:

```text
ExactReuseAdmitted
RecomputeRequired
ReuseBlocked
PriorComputationUnavailable
PriorComputationCorrupt
```

`ExactReuseAdmitted` binds the exact prior computation reference, current claim
and dependency-closure roots, comparison policy, independent check, and reuse
decision root. It does not contain or confer mutation admission.

Initial comparison is exact-root equality. A named equivalence relation is
allowed only after it has:

- a nominal policy and bounded subject;
- an independent falsifier;
- a complete comparison account;
- a real consumer; and
- explicit proof that it preserves the proposition's outcome and account.

An arbitrary callback, tolerant equality helper, or value-specific special
case cannot define reuse equivalence.

Corrupt retained bytes or a manifest/root contradiction produce
`PriorComputationCorrupt`. The candidate is rejected and the current request is
computed cold when possible. There is no hybrid repair that combines trusted
pieces of a corrupt artifact with current results.

## 8. Exact computation reuse

The first admitted mode is exact computation reuse:

```text
same exact claim
+ same qualified producer and lifecycle footing
+ same complete current dependency closure
+ same proposition-specific outcome and complete account
+ usable independent check
= reusable exact computation
```

Cold/warm parity covers the full outcome, every account terminal, findings,
residuals, coverage, assessments, roots, ordering, and multiplicity. A changed
finding, residual, coverage row, or unavailable terminal means the complete
computation is different even if its primary value is byte-equal.

Value-only reuse followed by construction of a fresh account is not initially
authorized. It is a different proposition and requires its own stage contract,
checker, parity proof, and consumer. Cross-producer reuse is likewise disabled
until separately qualified.

Decorator caches and memoization helpers may accelerate mechanical pure
functions. They cannot own semantic reuse or conceal a dependency account.
Negative caching requires the same complete-population proof as the negative
claim it stores.

## 9. Current-population incremental reconstruction

Population incrementality starts by freshly enumerating the current universe.
It never starts from the prior rows and assumes that their membership remains
current.

Current and prior units are matched only through an intrinsic, versioned
identity or an explicit checked crosswalk. Position, address, label, rendered
text, Python object identity, dictionary order, source ordinal, or `expr#N`
counter is not a durable computation-unit identity.

Every current unit receives exactly one disposition:

```text
CurrentUnitReused
CurrentUnitRecomputed
CurrentUnitNewlyComputed
CurrentUnitWithheld
CurrentUnitUnavailable
```

Every unmatched prior unit receives one retained removal row:

```text
PriorUnitRemoved
```

Removal from the current population is a current fact, not permission to erase
the historical row. The incremental account conserves both current and removed
prior units and explains each correspondence or lack of correspondence.

After unit decisions, the aggregate account and aggregate root are always
rebuilt from the current population and the retained removal account. The old
aggregate root is never reused as current merely because every surviving unit
was reusable.

## 10. Incremental plan and invalidation graph

An `IncrementalReconstructionPlan` is a non-authorizing computation plan. It
binds the current population, prior/current correspondence, dependency closure,
affected-unit relation, invalidation reasons, unit dispositions, removal rows,
and proposed execution order.

It does not decide:

- legal effective-time membership or `HistoryPlan`;
- legal precedence or same-date conflict resolution;
- target binding, provision identity, or lineage;
- transition admission or mutation order; or
- serving/publication selection.

Its dependency graph is run-local and proposition-local. Edges mean “this
computation unit requires that exact computation fact,” not legal dependence
or precedence. Initially, a cycle blocks reuse for the affected component; it
is not broken through input order or last-writer behavior.

Narrow invalidation requires a proved affected-unit relation and a falsifier
showing that an omitted neighbour cannot change the answer. Otherwise the
stage invalidates and recomputes as one unit. This fail-closed fallback is an
explicit disposition, not a hidden performance heuristic.

## 11. Invariant locality

Every invariant declares where it must be reevaluated:

```text
per-unit
changed-frontier
dependency-closure
global-population
external-freshness
```

Per-unit invariants may run on newly computed and recomputed units. A
changed-frontier invariant also requires a qualified frontier relation and an
omitted-neighbour falsifier. Dependency-closure invariants run across the
current dependency subgraph. Global-population invariants always run over the
fresh current population. External-freshness invariants always call their
current owner.

No invariant is skipped merely because every local primary value was reused.
Its locality declaration decides whether its current proof can be reused or
must be recomputed.

## 12. Qualification sequence

The target is adopted vertically and consumer-first:

1. perform a read-only census of semantic inputs, ambient dependencies, caches,
   artifact readers/writers, negative claims, population owners, and retained
   consumers;
2. qualify one pinned source-read computation for whole-request,
   request/process-local exact reuse without persistent storage;
3. qualify one bounded Finland compiled-operation member family for per-member
   exact reuse only after operation and residual accounting, with a freshly
   rebuilt aggregate and no transition reuse;
4. if justified, run a longest-proven-history-prefix lane in shadow while
   fully replanning and recomputing the suffix from the earliest mismatch; and
5. consider exact materialization reuse only after the materialization
   proposition itself is serving through its maintained cutover.

Each pilot states its stop, bank, parity/replacement, and deletion triggers
before implementation. A pilot remains observation-only until its qualified
contract, production consumer, cold/warm parity, adverse dependency tests, and
predecessor deletion gate are complete.

The history-prefix pilot does not select a state-history architecture. The
incumbent serving history remains authoritative until the independent history
adjudication chooses and qualifies a successor.

## 13. Current predecessor disposition

At the review base:

- `StageDependencySchema` provides a fail-closed mechanical declaration of
  unique string roles and role-map completeness. It is a useful seed, not a
  semantic dependency theorem;
- `StageDependencyDimension(role: str)` remains intentionally generic and must
  be narrowed or replaced only through qualified stage contracts;
- `StageReuseAdmission` is coupled to stored-artifact identity and compares
  declared dependency roots against live-head roots. It is scaffolding, not the
  target current closure/freshness/reuse decision;
- `StageArtifactIdentity` mixes implementation, semantic-input, evidence,
  policy/profile, and dependency roots. It is a mechanical projection, not a
  claim, computation, or dependency-closure identity;
- `StageArtifactStore` owns filesystem, locking, JSON/base64, and retention
  mechanics inside Core. It has no known non-test source consumer and remains
  subject to the computation-lifecycle consumer census and boundary decision;
  and
- the Finland cited-scope stage supplies one detached, test/qualification use
  of a five-role dependency schema. It demonstrates declared role-map
  completeness only; it is not a serving dependency contract, checked reuse
  owner, or incremental population cutover.

Useful exact comparison, corruption rejection, canonical role ordering, and
fail-closed missing/unknown-role behavior should be retained through a vertical
replacement. Storage-coupled reuse, live-head equality as freshness, string
roles without proposition ownership, and artifact identity as the dependency
account are predecessors to remove rather than extend sideways.

## 14. Cutover gate

A stage may claim exact reuse only when all of the following are true:

1. one real production producer and consumer use the nominal proposition;
2. the stage contract and dependency closure are qualified on that production
   route;
3. current freshness is re-evaluated per request;
4. the complete prior computation and independent check are reconstructed;
5. cold/warm full-account parity and corruption behavior pass;
6. changed, new, removed, unavailable, unresolved, and contradicted
   dependencies have production-path tests;
7. negative-space and omitted-neighbour falsifiers pass;
8. global invariants run on the fresh aggregate;
9. every reuse result still passes the downstream phase-local admission it
   requires; and
10. the replaced semantic reuse path is deleted or explicitly retained as the
    maintained boundary.

Persistence additionally requires a named retained consumer, strict codec and
manifest lifecycle, atomic boundary publication, old-version behavior, and a
retention/deletion owner. Operational usefulness does not waive semantic
qualification.

## 15. Nonclaims

This contract does not authorize:

- a public dependency schema or artifact format;
- a persistent cache or retained-artifact consumer;
- value-only or cross-producer reuse;
- transition-result, timeline, or materialization reuse;
- a state-history implementation or serving cutover;
- legal precedence, target binding, lineage, or mutation admission;
- provider/overlay assertions as semantic authority; or
- compatibility for unadopted internal artifacts.

## 16. Normative owner links

- Proposition computation, checking, retention, and reuse lifecycle:
  [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md)
- Overall semantic proposition spine:
  [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md)
- Pipeline planes, waists, and authority firewall:
  [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md)
- Intrinsic provision identity and lineage:
  [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md)
- Effective-time planning boundary:
  [LAWVM_SEMANTIC_SPINE.md §4.3](LAWVM_SEMANTIC_SPINE.md#43-effective-time-planner)
- Source-compilation dependency and whole-work program boundary:
  [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md)
- Process-local mutation admission:
  [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md)
- Materialization proposition and serving cutover:
  [LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md)
- Current implementation status:
  [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md)
