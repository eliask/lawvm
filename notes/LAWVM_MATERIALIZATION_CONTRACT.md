> **Status (2026-08-24):** Current. Kind: Normative materialization
> subowner. Authority: selected-state query, selection, cut, composition, and
> publication-firewall contract under `LAWVM_SEMANTIC_SPINE.md`. Owner: LawVM
> semantic architecture. Review base:
> `d9fff42d94a61c2b99ad43e566f29bef5f7b8a99`. Successor: none.

# LawVM materialization contract

## 0. Owned proposition and boundary

Point-in-time materialization answers one closed question:

> Given one exact serving-history subject, one exact legal-state query, and
> one closed materialization policy, which already-owned legal-state facts
> govern every relevant locus, and how do those facts compose into one complete
> legal-state value or one exact non-positive result?

Materialization is selection and composition. It may select committed version
occurrences, assignments, legal absences, and base state; relate selected
snapshots under a closed algebra; and assemble a legal-state value. It does not
interpret source language, lower or execute operations, resolve targets, infer
lineage, mint lifecycle or negative-space facts, repair topology, normalize
legal content, consult an oracle, or project publication text while deciding
the legal value.

The forward-only path is:

```text
exact MaterializationSubject + closed MaterializationRequest
  -> total locus and candidate selection
  -> SelectedLegalStateCut
  -> total SnapshotRelationSet
  -> pure legal-state assembly
  -> transition-local state validation
  -> MaterializationCompleted | MaterializationWithheld |
     MaterializationUnavailable
  -> independent MaterializationCheckResult
  -> optional CheckedMaterializationComputation
  -> optional publication/compatibility projection
```

Each arrow consumes only the typed owner immediately above it. Later stages
may carry source, operation, migration, or rendered text as evidence, but may
not re-derive selection or legal-state meaning from them.

`compile_timelines_ex`, `ProvisionTimeline`, and `materialize_pit_ex` remain
the serving history/PIT path until a separately qualified cutover. This
contract grants no serving, persistence, public-schema, stable-identity, or
legal-authority claim.

The target converges family by family inside `materialize_pit_ex`. It does not
create an indefinitely parallel `materialize_v2`, facade, or second serving
PIT rail. A qualified family replaces and deletes its predecessor semantic
branch while the serving function name and unmigrated profiles remain.

The assembled value domain, profiles, closed component product, commitment,
and independent state-checking laws are owned by
[LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md).
Materialization owns the query, cut, snapshot relations, and derivation into
that value; it does not redefine state equality.

## 1. Closed request

`MaterializationRequest` binds exactly:

```text
MaterializationRequest
  subject_ref
  query: LegalPITQuery
  policy: MaterializationPolicy
  request_root
```

`LegalPITQuery` carries:

- the exact work identifier;
- one legal instant;
- one closed query mode;
- one branch context;
- one closed applicability selection;
- one legal-state profile;
- one assembly profile; and
- one query root or exact locus scope.

Query mode, applicability, branch, state profile, and assembly profile are
closed variants, not free strings, callbacks, or large argument lists. A bare
`territory: str | None`, semantic `label_norm` callback, or independent
`expires_as_of` string is not part of the target legal-PIT request.

Legal PIT has one legal horizon. A comparison that intentionally uses another
horizon is a separate `ComparisonSnapshotQuery` on the evidence/projection
plane. It cannot alter which state the legal-PIT query selects.

The request root commits the subject reference, query, policy, schemas, and
profiles before selection. The selected result cannot define or silently
narrow its own request.

## 2. Exact materialization subject

`MaterializationSubject` is one immutable, call-local, non-public input
provided by exactly one serving-history owner. It binds:

- work identity and serving-history profile;
- the exact timeline map and root;
- the complete history-input account;
- the checked `TimelineVersionIndexAccount` and its root, supplied by the
  current [timeline-output owner](LAWVM_TIMELINE_OUTPUT_CONTRACT.md);
- produced-version, final-occurrence, placement, and assignment joins;
- one exact checked base-origin reference plus its base `LegalStateValue` and
  root for complete-state queries;
- version snapshot semantics;
- committed legal topology;
- checked identity-history and current/interval assignment facts;
- explicit legal negative space and lifecycle outcomes;
- complete candidate and locus populations;
- selection and composition policy roots; and
- the subject root.

It contains no source bytes, raw operative formula, operation executor, target
resolver, migration resolver, query-time absence-admission context, semantic
callback, oracle, renderer, or output sink.

Committed topology here means the exact ordered legal locus forest and
positive assignments specified by
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md). A current
address path, source wrapper, replay-fold tree, synthesized ancestor marker, or
publication container cannot substitute for it.

A complete legal-state materialization requires an exact base value derived
from the checked genesis/import boundary in
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md). A
base-less request may produce an `AddressedFragmentDiagnostic`; it cannot
produce a completed `unknown/unknown` statute or treat a fragment as a complete
legal state.

The current B-compatible subject profile may identify a locus by exact legal
address plus exact `ProvisionTimeline` root while declaring
`identity_status = NOT_COMPUTED`. This is an address-scoped transitional
selection claim, not provision continuity. A later identity-bearing profile
uses checked incarnation and assignment references and necessarily has new
subject and computation roots.

For the first bounded family, the sole subject provider is the final
`TimelineCompilationResult`, after its serving timeline map and complete
version-index account are frozen. A preview compilation, raw timeline mapping,
cache entry without its issues/accounts, post-return splice, or reconstruction
from `ReplayProducts` fields cannot supply the subject. If the final result
lacks the checked base-origin, base-state, topology, or snapshot-ownership
facts required for a completed profile, subject observation may still account
the available populations, but the materialization outcome is unavailable;
the compatibility base is never relabelled as checked.

## 3. Two total populations

Selection closes two different populations. They are never merged into one
implicit candidate universe.

### 3.1 Materialization loci

A locus is the unit for which the query owes exactly one outcome. Under an
identity-bearing profile it is keyed by:

```text
(incarnation_ref, assignment_ref, legal_address, branch_ref)
```

Under the transitional B profile it is keyed by:

```text
(legal_address, exact_timeline_root, identity_status=NOT_COMPUTED)
```

The subject declares the complete relevant locus population before selection.
No locus may appear only because a candidate happened to win.

For `BasePlusCompleteSubtreeProfile`, that finite denominator is exactly one
base-root locus plus one timeline locus for every independently selectable,
address-keyed `ProvisionTimeline` in the frozen subject. A legal child carried
inside a complete-subtree snapshot is snapshot content, not automatically a
separate selection locus. It becomes a separate locus only when the frozen
history/index owns an independently selectable timeline for it.

Each locus receives exactly one `LocusOutcome`:

```text
SelectedVersion
ExplicitlyAbsent
RetainBaseState
NoStateAtQuery
WithheldAmbiguous
Unavailable
```

`RetainBaseState` is allowed only when the subject explicitly binds the base
occupant and the frozen history says that no selected fact changes it.
`ExplicitlyAbsent` selects an upstream negative-state fact for the locus.
`NoStateAtQuery` records that complete lifecycle/assignment history proves no
legal occupant at the instant. Both require upstream legal-state or history
facts; neither is inferred from an empty candidate list.

The negative-state fact is an exact checked history occurrence produced from a
transition-owned opening event as specified by
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md).
An address-locus occurrence does not imply incarnation closure; an
identity-bearing absence requires the separately qualified lineage relation.

### 3.2 Candidate version occurrences

Every candidate occurrence relevant to a declared locus receives exactly one
`CandidateDisposition`:

```text
EligibleSelected
InactiveBeforeQuery
InactiveAfterExpiry
ExcludedByBranch
ExcludedByApplicability
ExcludedByQueryMode
SupersededByExplicitRelation
WithheldConflict
UnavailableFact
```

An occurrence is intrinsic to its frozen history/index subject. List order,
dictionary order, source order, operation order, lexical address order, and
query-local counters do not identify it or break a tie.

The first-profile candidate population is the complete final version-
occurrence population owned by the final timeline/index result, joined to its
exact timeline, effective interval, snapshot ownership, topology coordinate,
and explicit version-selection relation. Materialization neither reconstructs
candidate identity from `ProvisionTimeline` tuple position nor invents
query-local precedence from `operation_sequence`.

Selection uses only upstream effective intervals, branch/applicability facts,
assignment/history relations, and explicit precedence relations. An equal-rank
or otherwise incompatible set without an explicit relation is
`WithheldConflict`; it is never reselected or repaired later in the same
materialization wave.

## 4. Lifecycle and negative-space ownership

Legal absence, nonexistence, background restoration, succession, expiry
consequence, and assignment closure are history/state facts. Materialization
selects them; it does not mint them.

Consequently:

- query-time operation-origin admission is not a target materialization step;
- `TimelineAbsenceAdmissionContext` is a predecessor to an upstream
  `HistoryNegativeSpacePopulation` or equivalent checked owner;
- `content=None`, a tombstone, missing source, or missing candidate does not by
  itself prove legal absence;
- for a migrated family, `content=None` is only the one-way compatibility
  projection of a checked negative occurrence and is never parsed back into
  negative state;
- expiry arrives as an already-owned background restore, absence, successor,
  or withheld outcome; and
- changing the query instant does not mutate a history, identity-state, or
  legal-state root.

If the required lifecycle fact is missing or conflicting, the locus is
withheld or unavailable. Over-retention remains safer than an invented repeal.

## 5. Selected legal-state cut

Selection emits a frozen `SelectedLegalStateCut`, not an output tree. It binds:

- exact request, subject, query, and policy roots;
- every selected version snapshot;
- every selected legal absence;
- every retained base locus;
- every no-state locus;
- every withheld and unavailable locus;
- the snapshot-relation subject;
- complete locus and candidate accounts; and
- the cut root.

Every relevant locus appears exactly once. Every relevant candidate appears
exactly once in its candidate account.

A cut is complete only when no relevant locus is withheld or unavailable and
all required topology, snapshot-semantics, and base facts exist. An incomplete
cut remains a diagnostic/evidence object. It cannot occupy the completed
legal-state value slot, feed publication as a complete statute, or become clean
because a projection omits the unresolved loci.

## 6. Closed snapshot algebra

The first supported snapshot family is `CompleteSubtreeSnapshot`. It commits
one complete legal subtree at one committed locus. The architecture also names:

- `SparseOverlaySnapshot`, deferred until sparse ownership has its own checked
  algebra;
- `ExplicitAbsenceSnapshot`, backed by upstream negative state; and
- `LegalFacetSnapshot`, deferred until facet composition is explicit.

Snapshot kinds are not inferred from node shape, private attrs, missing
children, source wording, rendered text, or incumbent implementation behavior.

`SnapshotRelationSet` closes the relation proposition for every relevant pair
of selected snapshots. Every equal-locus or topology-overlapping pair records
exactly one explicit relation:

```text
Disjoint
DescendantOverlaysAncestor
CompleteAncestorMasksDescendant
ExplicitComposition
ConflictWithheld
```

The relation owner uses only committed legal topology, snapshot ownership,
exact coordinates, and explicit upstream relations. Address-label
normalization, body/chapter promotion, content similarity, operation ids,
source order, and traversal order cannot create a relation.

An overlapping pair with no unique valid relation is `ConflictWithheld`.
Relation ambiguity is not resolved by assembly order.

Cross-component disjointness may be proved by a committed topology-interval or
prefix partition rather than by materializing one `Disjoint` row for every
pair. The relation account commits the complete selected-snapshot population,
the overlap-component partition, every within-component pair relation, the
cross-component disjointness proof, counts, and root. This preserves semantic
totality without making quadratic storage part of the public contract.

## 7. Pure legal-state assembly

Assembly consumes exactly:

```text
exact base LegalStateValue
  + complete SelectedLegalStateCut
  + total SnapshotRelationSet
  -> candidate LegalStateValue
```

For the first family it installs complete snapshots, applies already-owned
explicit absences where the profile permits them, retains declared base loci,
and verifies that each selected fragment is consumed exactly once. It does not
execute amendment operations or reconstruct how a snapshot was produced.

Assembly uses a private one-shot workspace and closes a new immutable
`LegalStateValue`. A transition-local state validator may reject the candidate
before the producer returns it. That validator enforces construction
invariants; it is not the independent assurance checker and its success is not
a certificate.

If selected content or the checked base would need cleaning, label
normalization, topology promotion, sparse-tail recovery, or another repair to
become a valid legal-state value, the first profile is unavailable. The
missing transformation belongs to base origin, legal-state closure,
transition/history output, topology, or publication projection; assembly does
not imitate incumbent repair behavior for parity.

Assembly may use private non-semantic carriers after parentage is already
proved. It may not synthesize a legally real ancestor from a descendant
address, promote a rootless compartment from node kind, deduplicate equal
labels, or consult a source-order fold. Missing required topology makes the
completed result unavailable. Detailed topology-use and publication rules are
in [LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md).

The legal-state root commits only legal content, topology, finite negative
space, current identity/assignment state required by the selected profile, and
their closed schemas. Query/account/checker/publication metadata, source or
lineage history, coverage, and findings do not pollute that root.

## 8. Result algebra

The materialization producer returns one nominal
`MaterializationComputation`. Its `StageComputationHeader` binds the exact
claim and producer; its separate `MaterializationOutcome` and
`MaterializationAccount` bind their own roots. An external computation
reference commits those four roots without creating a self-commitment cycle.
The outcome is one of:

```text
MaterializationCompleted
MaterializationWithheld
MaterializationUnavailable
```

`MaterializationCompleted` carries one `MaterializedLegalState`, which binds
the exact request root, complete cut root, closed `LegalStateValue`, legal-state
root, and materialized-state root. It has no blocking locus, candidate,
relation, or assembly residual.

`MaterializationWithheld` carries a partial diagnostic cut if available and
the complete ambiguity/conflict population. It carries no completed
legal-state value.

`MaterializationUnavailable` carries the unavailable prerequisites or
unsupported family. It carries no completed legal-state value.

Invalid Python object construction remains a programming error and may raise.
An unsupported, absent, conflicting, or incomplete legal fact is a typed
semantic outcome, not an exception used to hide the input.

The nominal computation and its account do not embed an independent checker
result or seal. This preserves the common assurance boundary:

```text
MaterializationComputation
  + MaterializationCheckResult
  -> CheckedMaterializationComputation
```

`CheckedMaterializationComputation` is an assurance composition, not a new
legal value, retained artifact, or mutation capability.

## 9. Materialization account and conservation

`MaterializationAccount` commits the exact request/subject/profile roots, the
declared populations, every disposition and outcome, the cut/relation/assembly
roots or their non-positive terminals, findings, residuals, and
proposition-specific coverage.

Its arithmetic includes:

```text
locus_count
  = selected_version_count
  + explicit_absence_count
  + retain_base_count
  + no_state_count
  + withheld_locus_count
  + unavailable_locus_count

candidate_count
  = eligible_selected_count
  + inactive_before_count
  + inactive_after_expiry_count
  + excluded_branch_count
  + excluded_applicability_count
  + excluded_query_mode_count
  + superseded_count
  + conflicting_count
  + unavailable_candidate_count

selected_snapshot_count
  = assembled_snapshot_count
  + relation_withheld_snapshot_count

completed result:
  relation_withheld_snapshot_count = 0
  selected_snapshot_count = assembled_snapshot_count
```

The account additionally proves uniqueness, declared-population membership,
relation totality for every relevant selected pair, and one-shot fragment
consumption. Coverage describes this exact proposition and population. It is
not a generic positive certificate and cannot turn a withheld result into a
completed one.

## 10. Independent checking

`MaterializationCheckResult` consumes the frozen request, subject, nominal
computation, and account. Under a fixed check profile it independently
recomputes:

1. request and subject roots;
2. locus and candidate population equality;
3. every candidate disposition and locus outcome;
4. selected-cut membership and root;
5. every required snapshot relation;
6. assembly consumption and legal-state root;
7. conservation equations; and
8. the computation root.

The checker cannot rewrite the computation or choose a replacement value.
It has its own checker-result root and one typed outcome per required check.

The independent checker does not import or call a source parser, lowering
pipeline, planner, target/admission gate, operation mutator, timeline compiler,
serving materializer, migration resolver, oracle, or renderer. A shared
canonical codec/root primitive is acceptable; a shared semantic decision
helper is not independent merely because it lives in Core.

Poison tests make each forbidden dependency raise while the checker still
checks a frozen valid case. Reordering, duplicate, missing, surplus, tie,
wrong-root, and coherently rehashed tamper cases must fail.

## 11. Publication and compatibility firewall

`MaterializedLegalState` is the legal-state result. `IRStatute`, rendered text,
viewer rows, metadata-rich API payloads, and editorial displays are
publication or compatibility projections after that result exists.

A projection may consume `CheckedMaterializationComputation` when its public claim
requires independent assurance. It may not:

- repair or complete a withheld/unavailable result;
- infer legal absence from omitted output;
- normalize labels or content back into the legal-state root;
- turn issue, coverage, branch, territory, or checker metadata into legal
  content;
- reselect versions from a timeline; or
- present a diagnostic partial cut as a complete statute.

Projection roots remain separate and re-derivable. Deleting and rebuilding a
projection leaves request, cut, legal-state, computation, and checker roots
unchanged.

## 12. First qualifying family

The first bounded production family is `BasePlusCompleteSubtreeProfile`:

- one exact base legal state;
- one default enacted branch;
- one legal instant;
- no territory/applicability dimension beyond the fixed profile;
- permanent `CompleteSubtreeSnapshot` values only;
- exact committed topology and snapshot ownership;
- no migration or lineage ambiguity;
- no sparse overlay, facet, explicit-absence, expiry, or contingency family;
- no source/topology repair, semantic callback, or publication normalization;
  and
- no unresolved equal-rank or relation conflict.

The profile either produces a complete legal state or a withheld/unavailable
result. It has no degraded-complete mode.

Its only positive locus outcomes are `SelectedVersion` and
`RetainBaseState`. `ExplicitlyAbsent` and `NoStateAtQuery` are constructor-
ineligible until the legal-negative-state and lifecycle/assignment owners
qualify those facts for a later profile. A missing checked base yields
`MaterializationUnavailable`, never a partial statute in the completed slot.

Its sole subject provider is the final `TimelineCompilationResult`. Its first
semantic consumer is the qualified profile branch inside the existing
`materialize_pit_ex`; the first production caller is the final Finland replay-
product materialization call. The preferred real qualification candidates are
`2026/87 -> 2023/127` sections 3 and 4, with `2026/100 -> 2024/716` section 1
as replication. They are witnesses for complete detached subtree selection,
not hard-coded eligibility rules.

Qualification requires synthetic cases for disjoint and nested snapshots,
parent/child mask and overlay relations, base retention, permutation,
duplicate/missing/surplus candidates, equal-rank conflict, missing base,
missing topology, unsupported snapshot kind, and every conservation equation.
It also requires real production subjects, independent-checker poison tests,
serving-output comparison as evidence, and unchanged serving behavior while
the family is observation-only.

## 13. Cutover and predecessor retirement

Implementation proceeds in dependency order:

1. Census every current materialization argument, helper, semantic read,
   mutation, issue, result field, projection, cache dependency, and consumer;
   classify the exact first-profile eligibility boundary.
2. Build the closed request, final-result-backed subject, locus population,
   candidate population, and independent subject check in observation only.
3. Shadow total candidate/locus selection and the selected cut without tree
   assembly or serving change.
4. After an exact checked base/state exists, shadow complete-subtree relations
   and pure assembly, treating incumbent output only as comparison evidence.
5. Add the nominal completed/withheld/unavailable computation, complete
   account, and independent checker with forbidden-dependency poison tests.
6. Route only the qualified profile through that owner inside
   `materialize_pit_ex` and delete the old profile-specific selection, cleanup,
   topology, masking, callback, and degraded-complete semantics in the same
   reviewed change.

A selected family cuts over only after:

1. its exact serving consumer and subject provider are named;
2. all current producers, arguments, roots, projections, caches, and consumers
   are censused;
3. the new owner runs observation-only on the real production seam;
4. totality, deterministic roots, checker independence, and falsifiers pass;
5. comparison against the incumbent is classified as agreement,
   deterministic predecessor gap, unsupported new family, or explicit
   non-equivalence;
6. the maintained consumer switches to the completed/withheld/unavailable
   algebra; and
7. the predecessor semantic path is deleted for that family in the same
   change.

Compatibility wrappers remain only for named retained consumers and only as
projections from the new result. Each has a deletion trigger. No old root is
reinterpreted in place, and an identity-bearing profile requires an explicit
crosswalk from any retained address-keyed subject.

The current serving implementation and concrete gaps are recorded in
[LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md), not in this
normative target.

## 14. Normative owner links

- Overall proposition spine and assurance separation:
  [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md)
- Common claim/producer/check/seal/retention/reuse lifecycle:
  [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md)
- Pipeline planes, waists, and authority firewall:
  [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md)
- Legal-state value boundary:
  [LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md)
- Effective-time plan and checked history attempts:
  [LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md)
- Exact transition and atomic state consequences:
  [LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md)
- Identity, assignment, and history facts:
  [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md)
- Legal absence and total accounting:
  [DISCIPLINE_GATES.md](DISCIPLINE_GATES.md)
- Projection-plane rules:
  [PUBLIC_SCHEMA_PLANE_REGISTRY.md](PUBLIC_SCHEMA_PLANE_REGISTRY.md)
- Current implementation gap:
  [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md)
