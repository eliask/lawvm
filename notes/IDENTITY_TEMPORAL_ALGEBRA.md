> **Status (2026-08-24):** Current. Kind: Normative target architecture.
> Authority: provision identity subjects, incarnations, lifecycle, semantic
> version occurrences, address assignments, and checked lineage. Owner: LawVM
> legal-state/lineage boundary. Review base:
> `04a7177fca2983ebb9810a755ce3a0874a4c8d3b`. Successor: none.

# Relation-first identity, lineage, and temporal-state algebra

This specification owns provision identity and lineage inside the semantic
spine. It refines the general handoff in
[LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md) §4.8. It is a target
contract; current observation carriers and late timeline-rekey predecessors
are recorded in
[LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md).

## 1. Decisive rule

> A checked legal relation establishes identity; an identifier only names the
> established subject. A base checkpoint may import a horizon-limited
> incarnation without claiming its original entity or prehistory. Lifecycle
> closure never changes identity. Address changes are checked assignment
> transitions. Materialization only selects already committed facts.

The base-origin owner supplies the checked occasion for an establishment or
import request; it does not mint identity. Under
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md), enactment mode
may request establishment only for complete source-owned creation relations,
while imported-snapshot mode defaults to horizon-limited imported incarnation
or unresolved identity.

The closed progression is:

```text
source witness
  -> frontend-local lineage claim
  -> plan-bound lineage attempt
  -> exact-prestate binding and complete occupancy
  -> candidate structural + identity transition
  -> transition-local validation
  -> checked relation and successor state, or typed non-establishment
  -> independent assurance result
  -> timeline/materialization selection
```

Identifiers do not establish any arrow in this progression. Consequently:

```text
same address, label, text, eId, digest, or tree position
  != same legal provision

copy at destination + deletion at source
  != proved move or renumber

MigrationEvent or address-prefix rekey
  != intrinsic lineage

timeline or result order
  != provision identity

checker success, seal, or publication
  != mutation authority
```

## 2. Permanent distinctions

```text
source occurrence
  != legal identity subject

established provision identity
  != imported incarnation identity
  != unresolved provision identity

provision entity
  != provision incarnation
  != incarnation lifecycle state

incarnation
  != semantic version occurrence
  != timeline output occurrence

LegalAddress
  != address assignment
  != address-slot occupancy

compiled lineage claim
  != plan-bound lineage attempt
  != exact-prestate binding
  != checked lineage result

current legal-identity state
  != lineage history
  != projection

transition-local validation
  != independent assurance checking

support or authority evidence
  != semantic identity
```

An exact relation may join these objects. No object borrows another object's
identifier merely because the current implementation stores or renders them
together.

## 3. Exact propositions and owners

The first executable vertical is three serial propositions with separate
owners:

1. at one checked imported horizon, bootstrap horizon-limited imported
   incarnations, assignments, occupancy, and base version occurrences for one
   exact declared locus set, without claiming original entities or prehistory;
2. for one exact same-slot whole-node `Replace`, preserve one imported or
   established subject and its active assignment while advancing exactly one
   semantic version occurrence; and
3. for one frontend-local one-to-one address-reassignment claim, preserve one
   imported or established incarnation while closing its exact source
   assignment and opening one proved-vacant destination assignment atomically.

The third proposition remains the first **lineage-changing** family. The first
two precede it because they prove that identity starts from a checked legal
state, survives a real legal-value change, and remains distinct from version,
lifecycle, and address assignment before destination occupancy and movement
are introduced.

The frontend owns acquisition, parsing, the source-language claim, payload
normalization, and local qualification evidence. The transition owner binds
the exact prestate, constructs both successor candidates, and performs the
phase-local admission step. The identity transition validator owns the
relation laws. The independent checker consumes the frozen result and account
without acquiring mutation authority. Materialization owns selection only.

The initial vertical does not include split, merge, revival, temporary
suspension, partial descendant inference, or generic movement inferred from a
tree diff. Those remain proposition-specific work.

## 4. Identity domain

Every identity is interpreted in an explicit domain:

```text
LegalIdentityDomain
  work reference
  identity scheme and version
  modeled-history base
  legal-state profile
  branch/applicability profile
  domain reference
```

The domain states the modeled-history frontier. It does not imply that LawVM
knows the provision's original enactment, entity, or life before that frontier.
Address, label, text, source order, plan order, timeline ordinal, random ID,
Python object identity, and private workspace handles cannot fill an identity
gap.

## 5. Closed identity-subject outcome

Every in-scope legal node receives exactly one terminal identity-subject
outcome:

```text
LegalIdentitySubjectOutcome
  = EstablishedProvisionIdentity
  | ImportedIncarnationIdentity
  | ProvisionIdentityUnresolved
```

### 5.1 Established provision identity

```text
EstablishedProvisionIdentity
  domain reference
  entity reference
  incarnation reference
  checked opening relation reference
  modeled-history scope
  identity root
```

This outcome says that the modeled history contains a checked event or
relation sufficient to establish both the entity and the incarnation. Their
nominal references derive from that checked relation, not from surface
features.

Logical recipes:

```text
entity_ref = H(
  identity_domain,
  checked_entity_establishment_relation_ref,
  entity_role,
)

incarnation_ref = H(
  identity_domain,
  entity_ref,
  checked_incarnation_opening_relation_ref,
  incarnation_role,
)
```

### 5.2 Imported incarnation identity

```text
ImportedIncarnationIdentity
  domain reference
  imported incarnation reference
  checked imported-snapshot reference
  exact base-state root
  base profile
  base local legal-node reference
  base horizon
  entity identity = NOT_COMPUTED
  prehistory = NOT_COMPUTED
  identity root
```

An imported incarnation identifies the one tracked legal existence present at
the exact base horizon. It supports checked continuity from that horizon
forward. It does not fabricate an original entity, original opening event, or
pre-base lineage. Later acquisition of authoritative prehistory requires a
checked relation and, where identifiers were retained, an explicit crosswalk;
it does not reinterpret the imported reference.

Logical recipe:

```text
imported_incarnation_ref = H(
  identity_domain,
  checked_imported_snapshot_ref,
  exact_base_state_root,
  base_profile,
  base_local_legal_node_ref,
  base_horizon,
  imported_incarnation_role,
)
```

### 5.3 Unresolved identity

```text
ProvisionIdentityUnresolved
  domain reference
  exact subject locator
  reason code
  candidate or contradiction references
  required next proof
  unresolved root
```

Absence, ambiguity, collision, contradiction, and unsupported construction
families remain distinguishable. A bare `None`, a synthetic identity, or an
address-only fallback is not an outcome.

## 6. Nominal references and checked records

The semantic graph uses small nominal references:

```text
ProvisionEntityRef
ProvisionIncarnationRef
ProvisionVersionOccurrenceRef
AddressAssignmentRef
LineageEventRef
LineageRelationRef
```

Each reference is produced by one factory under one declared domain and
recipe. Rich records live in complete populations keyed by those references.
Evidence growth, lifecycle closure, assurance, or projection changes cannot
silently rekey them.

## 7. Entity and incarnation relations

A provision entity is established only when a checked relation proves the
subject under which one or more incarnations belong. It is not inferred from a
present address or conceptual similarity.

```text
ProvisionEntityEstablishment
  domain reference
  entity reference
  checked relation reference
  created incarnation reference
  construction family
  semantic discriminator
  establishment root
```

An incarnation is one continuous legal existence from an opening relation
until closure:

```text
ProvisionIncarnationEstablishment
  domain reference
  incarnation reference
  established entity reference or imported-base subject
  checked opening relation reference
  incarnation kind
  establishment root
```

The incarnation reference excludes terminal event, valid-to instant, current
lifecycle, address, content, authority assessment, checker result, seal, and
publication state. A closing event cannot mint a replacement identity for the
existence it closes.

## 8. Event semantic identity precedes outcome and plan identity

An event needs a stable semantic reference before its outcome records can cite
it. The event reference therefore derives from exact inputs rather than from
the outcome it will produce:

```text
event_semantic_ref = H(
  identity_domain,
  intrinsic_attempt_semantic_ref,
  compiled_occurrence_ref,
  source_continuity_or_lineage_claim_root,
  identity_subject_root,
  active_assignment_ref,
  legal_instant,
  branch_and_applicability_context,
  identity_event_family,
  identity_event_policy_root,
)
```

The exact `plan_bound_attempt_ref` and wave/member coordinate are carried as
execution context, not event identity. An unrelated plan change therefore
does not rekey the semantic event, while a changed intrinsic attempt or
declared semantic dependency does. The transition outcome may cite
`event_semantic_ref`; the event recipe cannot cite the outcome or any
identifier produced from it. This avoids an identity cycle. Output order,
terminal status, checker result, and publication do not enter the event
reference.

## 9. Initial lifecycle algebra

The first portable lifecycle algebra is intentionally only:

```text
IncarnationLifecycle
  = OpenIncarnation
  | ClosedIncarnation
```

`OpenIncarnation` records the identity subject and opening relation.
`ClosedIncarnation` retains that same subject and records the closing event,
legal instant, branch, and a proposition-specific reason.

Temporary expiry, suspension, contingent effect, partial revival, branch
withdrawal, and savings are not promoted into a universal Core lifecycle
ontology. A qualified proposition may model one of them with its own closed
state and checker. A later shared shape requires evidence from two maintained
frontends.

`NotYetCreated` is a query result, not lifecycle state for a nonexistent
object. A closed incarnation does not silently reopen.

## 10. Semantic version occurrence

A semantic version occurrence is nominally either an imported base occurrence
or a transition-produced occurrence:

```text
SemanticVersionOccurrence
  = ImportedSnapshotVersionOccurrence
  | TransitionProducedVersionOccurrence

ImportedSnapshotVersionOccurrence
  version occurrence reference
  identity subject reference
  checked imported-snapshot reference
  imported horizon
  branch
  version role
  legal-subtree value root
  producing legal-state root
  occurrence root

TransitionProducedVersionOccurrence
  version occurrence reference
  identity subject reference
  event semantic reference
  legal instant
  branch
  version role
  legal-subtree value root
  producing legal-state root
  occurrence root
```

An imported occurrence has no fabricated genesis event:

```text
imported_version_occurrence_ref = H(
  identity_domain,
  identity_subject_ref,
  checked_imported_snapshot_ref,
  imported_horizon,
  branch,
  version_role,
  legal_subtree_value_root,
)
```

A transition-produced occurrence uses the intrinsic event:

```text
transition_version_occurrence_ref = H(
  identity_domain,
  identity_subject_ref,
  event_semantic_ref,
  legal_instant,
  branch,
  version_role,
  legal_subtree_value_root,
)
```

Including the subtree root makes the occurrence commit to the value it names
without rekeying it for an unrelated change elsewhere in the whole legal
state. The producing whole-state root remains in the occurrence record and
account. The pre-outcome event reference avoids a circular recipe. Recorded
time, authority regime, admission result, checker result, seal, and
publication remain on distinct planes and do not enter version identity.

A semantic version occurrence is not a final timeline output occurrence.
Serving may join the two through an exact checked relation but cannot derive
semantic identity from a map coordinate or output ordinal.

## 11. Address assignment and complete occupancy

An address assignment is nominally imported-open or transition-opened. An
imported assignment says only that LawVM models it as active from the checked
horizon forward; it does not invent the original legal opening event or
pre-horizon interval. Every assignment reference excludes how or when it later
closes:

```text
OpenAddressAssignment
  = ImportedOpenAddressAssignment
  | TransitionOpenedAddressAssignment

ImportedOpenAddressAssignment
  assignment reference
  identity subject reference
  legal address
  branch/applicability domain
  modeled from horizon
  imported-assignment relation reference
  prehistory = NOT_COMPUTED
  assignment policy reference
  opened root

TransitionOpenedAddressAssignment
  assignment reference
  identity subject reference
  legal address
  branch/applicability domain
  valid from
  opening event semantic reference
  assignment policy reference
  opened root

assignment_ref = H(
  identity_domain,
  identity_subject_ref,
  legal_address,
  branch/applicability domain,
  opening_occasion_ref,
  assignment_policy_ref,
)
```

Closure is explicit:

```text
ClosedAddressAssignment
  same assignment reference
  closing event semantic reference
  valid to
  typed closure reason
  closed root
```

Only a named close constructor may create the closed variant. `valid_to` and
the closing event never enter `assignment_ref`.

The binder enumerates the complete destination occupancy population for the
exact address, branch/applicability domain, instant, and profile:

```text
DestinationOccupancy
  = DestinationVacant
  | DestinationOccupiedBySubject
  | DestinationOccupiedByMultipleSubjects
  | DestinationOccupancyUnavailable
```

A positive reassignment requires the exact source assignment and a
profile-permitted destination result. The first family requires
`DestinationVacant`; every occupied result is a typed collision with no
mutation. A missing lookup is not vacancy.

### 11.1 Address reuse and cycle law

A timeless `from_address -> to_address` cycle is not a universal identity
failure. This can be coherent when its assignment occurrences are ordered and
non-overlapping:

```text
t1: subject X holds assignment A1
t2: A1 closes; assignment B1 opens
t3: B1 closes; a new assignment A2 opens
```

The target invariants are acyclic event dependencies, legally well-founded
event order, exact close-to-open relations, non-conflicting assignment
intervals, and at most one positive occupant for one address slot in one exact
context. The old global address-transition DAG check remains a safety
property of the timeless chain resolver only. It must not reject an ordered
`A -> B -> A` history after assignment-history selection becomes canonical.

## 12. Frontend claim, plan, and exact binding

Effective-time plan membership, envelopes, and plan-bound lineage attempts are
owned by [LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md).
Complete immediate-prestate candidates, one-shot admission, and atomic
structural/identity consequence commit are owned by
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md).
This identity algebra supplies the identity/assignment predicates and
consequences; neither adjacent owner may infer them from address or text.

The first source-language claim is frontend-local:

```text
PreserveIncarnationAtNewAddressClaim
  source claim reference
  exact source witness
  old source address expression
  new destination address expression
  claimed construction family
  claimed descendant scope
```

The planner carries a plan-bound lineage attempt. It does not decide current
identity:

```text
PlanBoundLineageAttempt
  claim reference
  plan occurrence reference
  conservative source/destination envelope
  required binding and occupancy facts
  policy reference
```

The binder consumes the exact legal and identity prestates. It returns:

- the exact established or imported identity subject;
- the exact active source assignment;
- the complete destination occupancy result;
- the enumerated moved descendant population when the claim covers a
  container; and
- a typed absence, ambiguity, collision, contradiction, or unavailability for
  every failed requirement.

Binding cannot mint identity, broaden the plan envelope, infer continuity from
a migration graph, or replace an unresolved source subject with a
destination-address match.

## 13. First checked transition families

### 13.1 Same-slot whole-node Replace continuity

The first identity-bearing transition consumes the existing Finland exact
whole-node `Replace` family. It asks whether the bound occupant continues as
the same imported or established subject while its legal value changes at the
same active assignment.

Positive admission requires one exact open subject/assignment/occupancy
binding, an exact same-slot whole-node `Replace`, a complete legal-node
payload, exact legal instant and branch/applicability context, and no move,
relabel, renumber, repeal, or rebirth claim. Address, label, `eId`, equal text,
or operation identity alone never proves continuity.

An applied transition produces:

```text
SameIncarnationVersionAdvanced
  event semantic reference
  unchanged identity subject and lifecycle
  unchanged assignment and occupancy
  before and after semantic version occurrences
  before and after identity-state roots
  exact identity-history append
  consequence root
```

It changes only the legal subtree value, current version reference, and
identity history. `NO_WRITE` produces no version occurrence and no identity
change. Every non-applied terminal returns the exact identity state and
history prestates.

### 13.2 One-to-one address reassignment

The first lineage-changing family qualifies exactly one one-to-one address
reassignment that preserves one known established or imported incarnation.
Its source language may describe a move, renumber, relabel, or equivalent
jurisdiction-local construction, but the shared semantic proposition remains
the exact reassignment relation.

The reassignment family requires:

1. one exact source identity subject and open source assignment;
2. one exact destination address and complete destination occupancy;
3. a leaf move or a complete, explicitly enumerated descendant population;
4. exact structural before/after roots and mutation footprint;
5. one close of the source assignment and one open of the destination
   assignment;
6. preservation of the incarnation reference;
7. one new semantic version occurrence recording the legal-state/assignment
   consequence even when the legal content root remains equal; and
8. one terminal disposition for every declared structural and identity unit.

The transition workspace constructs the legal-tree and identity-state
successor candidates together. The existing structural transition terminal
owns the combined outcome; lineage attaches a typed consequence and does not
introduce a second, competing transition-terminal hierarchy. If structural or
identity validation fails, neither successor candidate escapes.

The positive consequence is explicit:

```text
AddressReassignmentDelta
  event semantic reference
  identity subject reference
  source assignment before
  source assignment after close
  destination assignment opened
  source and destination addresses
  legal instant and branch
  resulting semantic version occurrence
  delta root
```

The existing structural terminal carries one closed identity consequence:

```text
IdentityConsequence
  = SameIncarnationVersionAdvanced
  | AddressReassignmentApplied
  | NoLineageChange
  | ContinuityUnresolved
  | AddressCollision
  | LineageInputUnavailable
```

An applied same-slot profile has exactly one
`SameIncarnationVersionAdvanced`; an applied reassignment profile has exactly
one `AddressReassignmentApplied`. A no-write has `NoLineageChange`. A failed,
unavailable, unbound, or unadmitted attempt changes no identity state. A
postwrite validation failure exports no new version occurrence or opened or
closed assignment.

## 14. Current identity state and lineage history

Current legal identity state is a compact immutable value:

```text
LegalIdentityStateValue
  identity domain
  exact declared coverage scope
  current identity-subject population
  current lifecycle population
  current address-assignment population
  current address-occupancy population
  current semantic-version references
  profile-required retired-subject summary references
  identity-state root
```

It does not contain the full historical event ledger. The history owner
separately retains:

```text
LegalIdentityHistory
  imported-bootstrap relation population
  establishment relation population
  lineage event population
  assignment open/close events
  checked relation population
  semantic version occurrence population
  lifecycle transition population
  history root
```

The first executable profile is scoped: loci outside its exact declared set
are not asserted as computed, unresolved, or absent by this computation. The
current value may reference historical records needed to explain its
state. It does not duplicate them into a mega-state object. The legal-state
transition result and its account state exactly which current and historical
roots changed.

Logical current-state root:

```text
identity_state_root = H(
  identity_domain_root,
  exact_coverage_scope_root,
  canonical_current_subject_population,
  canonical_current_lifecycle_population,
  canonical_current_assignment_population,
  canonical_current_occupancy_population,
  canonical_current_version_population,
  canonical_profile_required_retired_summary,
)
```

During observation qualification, the serving legal-state profile continues
to declare identity and assignments unrepresented. Cutover introduces a new
profile/root composition over the legal content/topology root and the legal
identity-state root. Old legal-state roots retain their old meaning.

The profile composition and value-equality boundary are owned by
[LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md).
This identity algebra establishes the checked relations that the
identity-bearing state profile consumes; state closure does not mint them.

## 15. Producer result and account

The imported bootstrap returns scoped current state/history plus a complete
per-locus account:

```text
ImportedIdentityBootstrapResult
  scoped identity-state value
  scoped identity-history value
  imported-bootstrap account

declared bootstrap loci
  = imported-incarnation-bound
  + no-positive-base-occupant
  + ambiguous-base-occupant
  + occupancy-unavailable
  + identity-contradicted
  + unsupported-shape

for each positive imported locus:
  imported subjects = 1
  open assignments = 1
  current occupants = 1
  base version occurrences = 1
  entity identities = 0
  prehistory claims = 0
```

Each transition producer returns the canonical value plus a complete account:

```text
LegalIdentityTransitionResult
  successor legal-state value
  successor identity-state value
  appended identity-history facts
  structural/identity consequence
  producer account

LegalIdentityTransitionAccount
  exact input and output roots
  declared structural and identity denominators
  one terminal per denominator member
  bindings and occupancy witnesses
  mutation-boundary and outside-footprint proof references
  unresolved and rejected rows
  policy/profile references
```

The account does not embed the independent checker result, seal, publication
state, or authority grant. Uncertainty and rejected candidates remain on the
evidence plane and cannot disappear because a current value was produced.

Its conservation laws include:

```text
declared identity-bearing attempts
  = applied same-slot version advances
  + applied reassignments
  + no-lineage-change terminals
  + collisions
  + continuity-unresolved terminals
  + transition-not-applied terminals
  + unavailable terminals

for each applied same-slot Replace:
  preserved incarnation count = 1
  retained assignment count = 1
  new semantic version count = 1

for each applied one-to-one reassignment:
  closed assignment count = 1
  opened assignment count = 1
  preserved incarnation count = 1
  new semantic version count = 1

every assignment before:
  retained unchanged | closed by the exact event

every assignment after:
  retained from before | opened by the exact event
```

## 16. Transition validator and independent checker

The transition-local validator is inside the legal transition boundary. It
checks the candidate against the exact inputs and rejects before return. It may
use the transition's private workspace but cannot rewrite a failing candidate
into a passing one.

The independent checker is a later assurance producer. It consumes the frozen
claim, plan occurrence, prestates, result, and account. It cannot invoke the
source parser, planner, producer target resolver, transition mutator, timeline
rekeyer, materializer, or oracle. It cannot repair or authorize the result.

The bootstrap checker independently recomputes exact base-origin/state/scope
membership, imported-subject, imported-assignment and imported-version
recipes, current state/history roots, and the no-entity/no-prehistory
conservation law. The same-slot checker additionally proves that the subject,
lifecycle, assignment, and occupancy are unchanged; the legal diff is exactly
one same-slot `Replace`; `APPLIED` creates exactly one new version occurrence;
and `NO_WRITE` or any non-applied terminal creates none. The reassignment
checker then adds complete destination occupancy, exact assignment close/open,
complete moved population, and outside-footprint invariance.

It verifies at least:

1. every identity reference recomputes from its declared relation or exact
   imported-base recipe;
2. imported identity makes no entity or prehistory claim;
3. lifecycle and assignment closure preserve stable references;
4. version occurrences bind exact legal roots and exclude authority/assurance;
5. every declared unit has one terminal disposition;
6. node/subject/source-assignment binding and destination occupancy are
   complete;
7. the one-to-one reassignment relation is exact;
8. before/after legal, current-identity, and history roots recompute;
9. no outside-footprint fact changed;
10. structural and identity effects describe one atomic transition; and
11. no private handle, ordinal, path, label, text similarity, or object
    identity established a legal identity.

Checker success is evidence, not mutation authority.

## 17. Timeline and materialization handoff

The serving timeline remains the current serving owner until a deliberate
cutover. During migration, a `MigrationEvent` may be a compatibility
projection derived from a checked lineage outcome. It cannot independently
prove continuity, identity, or reassignment.

That compatibility projection derives only from the exact closed source
assignment, exact opened destination assignment, legal instant, and checked
transition event. A serving timeline/version row may carry internal joins to
the identity subject, version occurrence, assignment, and event references.
Those joins are not public schema fields and do not replace the timeline
output owner's own occurrence identity.

The target materializer consumes:

```text
frozen legal history
  + checked identity-history facts
  + current/interval assignment index
  + exact closed request
  -> selected legal-state cut
  -> completed legal value or withheld/unavailable result
  + derivation account
```

The full request, locus/candidate totality, cut, snapshot, assembly, assurance,
and publication rules belong to
[LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md).
An address-keyed transitional subject declares identity not computed; it does
not silently stand in for this algebra's incarnation/assignment profile.

It selects. It does not:

- fold `MigrationEvent` chains;
- infer continuity from address-prefix replacement;
- reconstruct same-wave movement;
- choose native versus migrated history;
- infer native rebirth from a later insertion;
- repair source/destination ambiguity; or
- rescan source or rendered text.

Changing `as_of` changes only the selection and account. It does not change a
legal-state, identity-state, or history root.

## 18. Repeal, reinsertion, and later families

The first qualified permanent-repeal product records checked address-locus
negative state without claiming provision identity. An identity-qualified
permanent repeal later closes the exact incarnation and active address
assignment while retaining their historical records. Address vacancy,
incarnation closure, and assignment termination are distinct facts; the first
does not prove the other two.

The complete negative-state qualification and cutover programme is
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md).

A later insertion at the same address closes an address-vacancy interval only
through a checked new assignment and proves no continuity. It establishes a
new incarnation only through a checked construction rule. The old incarnation
does not reopen. Same-entity
succession, revival, split, merge, suspension, temporary expiry, cross-branch
movement, and partial-container movement each require their own source claim,
closed relation algebra, validator, and checker before any shared promotion.

Core does not infer these families by rescanning prose or comparing before and
after trees.

## 19. Identity-scheme migration

Changing an identity algorithm produces a total crosswalk:

```text
IdentitySchemeCrosswalk
  old scheme and declared old population
  new scheme and declared new population
  exactly one terminal per old reference
  complete predecessor account per new reference
```

Closed statuses are:

```text
EQUIVALENT
SPLIT
MERGED
NOT_EQUIVALENT
UNRESOLVED
```

Address or text similarity may propose candidates but cannot validate
equivalence. Old references retain their old meaning. Public or retained
consumers migrate only after semantic equivalence and crosswalk completeness
pass. No public or persistent identity scheme is created by this target.

## 20. Qualification witnesses

The first Finland bootstrap/continuity candidates are `2023/127` sections 3
and 4 with `2026/87` as their sequential exact-Replace stream, replicated by
`2024/716` section 1 with `2026/100`. They are qualification candidates, never
hard-coded eligibility rules. A current-head census must still select one real
one-to-one reassignment witness and a nearby negative source shape before that
family is implemented.

The vertical is not qualified without production-path tests for at least:

- imported-base continuity over the exact scoped loci with no entity,
  original-opening, or prehistory claim;
- applied same-slot Replace advancing exactly one semantic version, with
  no-write and failed attempts advancing none;
- a positive leaf reassignment and a complete enumerated-container
  reassignment from the current-head census;
- occupied destination, multiple destination occupants, and unavailable
  occupancy, all with no mutation;
- missing, stale, ambiguous, or wrong-subject source assignments;
- branch, legal-instant, and policy mismatch;
- same-label or same-content destination candidates that do not prove
  continuity;
- repeal/reinsertion at the same address creating no implicit continuation;
- ordered, non-overlapping `A -> B -> A` assignment reuse remaining
  representable, while a same-instant unordered conflict is withheld;
- structural success paired with identity failure and identity success paired
  with structural failure, neither leaking a candidate;
- an altered producer result/account rejected by the independent checker; and
- one real-corpus witness plus a nearby negative source-language shape.

## 21. Promotion, cutover, and nonclaims

Implementation order is fixed:

1. census every current identity, lifecycle, assignment, migration, rekey,
   native-rebirth, timeline, materialization, cache, codec, and projection
   consumer—including cross-frontend observation lanes such as Estonia's
   non-authorizing snapshot-identity producer—and select the real reassignment
   witness;
2. land the Finland scoped imported bootstrap and independent checker in
   observation only;
3. shadow same-slot continuity from the frozen exact-Replace results;
4. place legal and identity candidate construction in one private transition
   workspace, cut the selected Replace profile over atomically, and delete its
   duplicate identity-not-computed/address-derived/version scaffold;
5. attach checked internal timeline joins without changing placement or
   public bytes; and
6. only then shadow and qualify one-to-one reassignment, project
   `MigrationEvent` one way, switch its maintained consumer, and delete that
   family's address-chain/rekey/materialization predecessor semantics.

The serving `compile_timelines_ex`/`ProvisionTimeline` history and
`materialize_pit_ex` PIT owner remain unchanged throughout these first steps.

The first implementation remains frontend-local. A shared Core primitive
requires a second real maintained frontend with the same identity proposition,
failure algebra, and checker boundary. The second frontend is a falsifier, not
a user of the first frontend's local class.

A selected-family cutover removes, for that family:

- direct `MigrationEvent` construction as the continuity owner;
- address-only continuity and source/destination fallback;
- prefix-rekey ownership and query-time lineage selection;
- materialization-time migration reconstruction;
- structural-renumber metadata used as semantic authority; and
- any late parser or raw-text reach-back.

Compatibility projections may remain only when derived from the checked
result and explicitly retained for a named consumer.

This specification does not create:

- public or persistent provision identifiers;
- complete historical lineage for any statute;
- original-enactment or entity identity from a base checkpoint;
- a universal lifecycle or lineage-event ontology;
- generic split, merge, revival, or rebirth support;
- a serving timeline/PIT cutover;
- public schema or institutional/legal-authority claims; or
- mutation authority from identity, validation, checking, sealing, or
  publication.

Qualification requires the real transition owner, direct consumer,
independent checker, complete accounting, synthetic and real-corpus witnesses,
and deletion of the selected family's superseded late identity/rekey owner.
