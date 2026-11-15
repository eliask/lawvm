> **Status (2026-08-24):** Current. Kind: Normative target programme.
> Authority: detailed legal-negative-state subowner under `AGENTS.md`,
> `LAWVM_PIPELINE_CONTRACT.md`, and `LAWVM_SEMANTIC_SPINE.md`. Owner: LawVM
> semantic architecture. Review base:
> `941023cf253ce923e7c1c4f66ef60713af5c8ddd`. Successor: none.

# LawVM legal negative-state programme

## 0. Owned proposition and current disposition

This programme answers one question:

> For one exact legal-state subject, branch/applicability context, and legal
> interval, what checked fact establishes that the subject is positively
> absent, and which transition created or ended that absence?

Legal absence is a transition-created legal-state fact. It is not the failure
to find positive content.

This is a target contract, not an implementation or cutover claim. The current
serving history owner remains `ProvisionTimeline`; the current PIT query remains
`materialize_pit_ex`. Current `content=None`, absence-admission, and tombstone
paths remain predecessors until a named family completes the producer,
history, consumer, and deletion sequence below.

**Implementation frontier (2026-11-15):** the selected cut now distinguishes an
exact source-backed permanent whole-node repeal from an unsourced
`content=None` snapshot. `LocusOutcome.VACANT` requires a
`ProvisionWriteOrigin` with `REPEAL`, exact original/landed target equality,
permanent variant, no expiry/applicability, and a source. The cut retains the
vacancy and its reason; forged or non-exact deletions remain `UNAVAILABLE`
with `negative_snapshot`. The completed value is deliberately withheld because
the current address-closed V1 value has no explicit negative-occupancy
component. The value-profile successor is the next owner decision; it must
consume this retained vacancy rather than re-derive the repeal.

The first implementable product is address-locus negative state for one exact
whole-node permanent-repeal family. Identity-qualified incarnation closure is
a later strengthening that waits for exact lineage and address-assignment
ownership. Shared Core promotion waits for a second maintained frontend that
proves the same semantic shape.

This programme grants no public schema, persistence, portable authority,
serving cutover, or B-to-alternative-history promotion.

## 1. Permanent distinctions

```text
structural node removal
  != legal repeal
  != incarnation closure
  != address-assignment termination
  != address-locus vacancy
  != selected legal absence
  != publication omission

absence of positive evidence
  != evidence of legal absence

source-and-rule-proved initial negative fact
  != transition-created address vacancy
  != transition-created incarnation closure

permanent repeal
  != temporary expiry
  != suspension
  != non-commencement
  != out-of-scope applicability
  != unavailable source
  != unmodelled history

closed incarnation
  != vacant address locus

vacant address locus
  != invalid or nonexistent legal address

negative-state event
  != negative-state interval
  != timeline negative occurrence
  != content-null compatibility version
  != tombstone projection
  != materialization result

no version at query
  != selected negative region

same address reused
  != old incarnation revived
```

The following do not establish legal absence by themselves:

- `ProvisionVersion(content=None)`;
- a missing selected version or positive-map row;
- an expired temporary version;
- unavailable source or an unresolved target;
- a parser that emitted no operation;
- an omitted publication shell;
- a `TombstoneRecord`; or
- omission from an official consolidation.

Each is evidence, a predecessor representation, a projection, or a typed
frontier. None may be promoted by complement inference.

The base-origin owner may elaborate a `ProvedLegalAbsence` only from an exact
source witness and legal rule under its declared initial-state profile. That
source-owned initial fact remains distinct from this programme's
transition-created negative occurrence. A base-source gap or omission proves
neither; see
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md#5-source-gaps-are-not-legal-absence).

## 2. Two independent negative-state axes

### 2.1 Address-locus vacancy

An address-locus negative region states:

> No legal node occupied this exact typed locus during this exact interval and
> context.

Its subject binds the exact work, typed legal locus, topology profile, branch,
applicability context, and subject root. A bare address does not identify the
region. Labels, `eId`, source or timeline position, operation sequence, and
Python object identity are forbidden intrinsic identities.

The region opens only from a checked transition consequence. It closes only
from a checked positive assignment or another exact topology disposition. A
later observer finding similar text at the same label cannot close it.

### 2.2 Incarnation closure

An incarnation-closure fact states:

> This exact legal incarnation does not continue after this exact closure
> transition.

It binds an exact entity reference, incarnation reference, closure instant,
closure kind, producing transition, identity-state roots, and branch/authority
context. It remains terminal even when a new incarnation later occupies the
same address.

### 2.3 Qualification boundary

The first product is address-locus scoped because current serving identity and
assignment ownership is incomplete along this path. It may not claim entity
continuity, incarnation closure, assignment termination, or the relationship
between two same-label nodes.

Address-only and identity-qualified consequences are distinct nominal
variants. Optional identity fields or an `identity_computed` boolean may not
smuggle an unproved identity claim into the first product.

## 3. First closed family

The first family is one exact whole-node permanent repeal:

```text
action                 permanent repeal
target                 one complete typed node at one exact locus
prestate               one unique substantive positive occupant
candidate population   complete and accounted
mutation               remove that exact node and subtree
topology                no surviving target shell or descendant repair
branch/applicability    one closed context
legal instant           one exact instant
fallback                none
```

It excludes:

- partial or facet-only repeal;
- repeal that preserves descendants or reconstructs a wrapper;
- suspension, temporary expiry, or conditional repeal;
- repeal plus replacement or reassignment at one instant;
- move, renumber, split, merge, rebirth, or cross-work migration;
- unresolved applicability or target scope; and
- any target that requires live-unique or other recovery.

The first real witness is selected by a current-corpus absence and repeal
census. Existing exact-Replace witnesses do not qualify merely because their
transition mechanics are nearby. A synthetic witness qualifies mechanics but
cannot replace a maintained real consumer. If Finland has no fully closed
witness, use the first maintained frontend that does.

## 4. Event and value algebra

### 4.1 Immutable opening event

An address-negative opening event binds:

```text
exact locus subject
opening transition outcome reference
opening legal instant
negative kind = permanent-repeal vacancy
exact before-target commitment
exact after-locus observation
opening event identity and root
```

The event is immutable. A later close does not patch it with an end date.

### 4.2 Immutable closing event

A closing event binds the opening event, checked assignment or transition,
closing instant, new positive occupant, and its own identity/root. Closing an
interval is a lifecycle transition, not a `dataclasses.replace` convenience.

### 4.3 Derived interval

The address-locus negative region is derived from the opening event and either
one checked closing event or an explicit open-ended variant. Its region
identity follows the opening occurrence; its root also commits the close state
and exact half-open interval. Opening and closing occurrences are immutable
history facts; closing a region never patches the opening occurrence. An
immediate same-instant positive replacement is one atomic positive-to-positive
transition, not a zero-length vacancy. Only an explicit checked precedence
relation may establish an intervening negative interval.

### 4.4 Closed occupancy consequences

Removing content does not always open a vacancy. Every removal receives one
closed occupancy consequence:

```text
negative region opened
immediate checked reassignment
locus retired from topology
occupancy consequence unavailable
occupancy consequence contradicted
```

Only `negative region opened` is eligible in the first family.

### 4.5 Closed legal-state value

The target state is not a positive tree plus an unrelated tombstone list. It
is a closed legal-state value containing positive content/topology, current
identity state where required by the profile, current negative state, exact
profile, and state commitment. The negative component accounts for active
negative address regions, closed incarnations where qualified, and its root;
occupancy and assignment joins are checked against their own current-state
components.

The value/profile/commitment owner is
[LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md).
This programme creates and histories checked negative facts; the state value
contains only the active negative component required by its exact profile.
The current vacancy value does not contain its source bytes, originating
operation, opening instant, transition producer, or checker. Those belong to
the checked computation and immutable history occurrence. Two legal-state
values may therefore have the same current vacancy component and different
lawful histories.

For one declared locus population:

```text
declared loci
  = positively occupied
  disjoint-union explicitly negative
```

No locus is positive and negative in the same exact context. Unavailable or
contradicted required loci remain in the closure account and prevent a
positive whole-state outcome. No unenumerated complement is claimed.

## 5. Atomic transition law

The common exact-binding, ephemeral-admission, and transaction law is
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md).
This document specializes its consequence profile for exact permanent repeal:
structural removal and address-locus negative state commit together or both
roll back.

Before mutation, exact-prestate binding establishes one positive target, one
complete candidate population, one exact locus subject, permanent-repeal
semantics, the immediate prestate, and closed branch/applicability context.

Only a checked `TransitionApplied` first-family outcome atomically emits:

```text
exact structural removal outcome
address-negative opening event
complete negative-consequence account
```

An identity-qualified transition later also emits incarnation closure,
address-assignment termination, and the checked identity-state transition.

No opening event, closure fact, assignment end, history occurrence, or
tombstone may escape `TransitionBenignNoWrite`, `TransitionRejected`,
`TransitionWithheld`, `TransitionUnavailable`, `TransitionContradicted`, a
failed-before-write attempt, a failed-after-write audit, or a rolled-back
candidate. Every such non-applied outcome returns the exact positive and
negative prestate and exports no opening occurrence. Structural and
negative-state commit are one atomic consequence.

A missing target is not idempotence proof. A benign no-write is available only
when current state contains the exact matching active negative region or
qualified closure under the action's declared idempotence policy.

During migration, a structural removal without a closed negative consequence
is a typed gap. `content=None` cannot be used to make that account look
complete.

## 6. Identity and root law

Opening and closing identities commit intrinsic semantic discriminators: the
exact subject root, producing transition occurrence, legal instant, and
negative kind. Region identity follows the opening occurrence. Incarnation
closure identity additionally commits the exact incarnation and closure kind.

List order, dictionary order, source order, workspace handles, rendered
labels, Python identity, and operation sequence as the sole discriminator are
excluded.

Named comparisons distinguish:

```text
same negative-locus subject
same negative-region occurrence
same negative interval
same incarnation closure
same complete negative consequence
same materialized absence
```

Default dataclass equality is not a substitute for these relations.

## 7. Incumbent history projection

`ProvisionTimeline` remains the sole serving history owner. This programme
does not introduce a parallel history.

Checked negative consequences enter that owner's one private workspace as
non-executable history inputs. Each reaches exactly one disposition:

```text
indexed negative occurrence
withheld context collision
withheld temporal conflict
withheld positive-negative collision
unavailable history subject
contradicted history projection
```

A semantic timeline negative occurrence is a distinct legal-history species
that references the checked transition consequence. It never reconstructs one
from an operation or null content. A compatibility `ProvisionVersion` with
`content=None` may be projected from that occurrence, but it is not the
occurrence and cannot reconstruct it.

During compatibility migration, the one-way relation is:

```text
checked timeline negative occurrence
  -> ProvisionVersion(content=None) compatibility projection
```

The reverse relation is forbidden. The complete history account binds the
projection relation, and the occurrence is placed before the incumbent map and
account freeze. A post-compile splice, second timeline, operation remint,
operation execution, target re-resolution, or source/oracle reach-back is not
history production.

During the in-place migration, the sole history result may expose its incumbent
positive timeline map, the new negative-occurrence population, and an exact
one-way compatibility crosswalk together. That is one qualified history
product, not a peer timeline or a second legal-state fold.

## 8. Selection-only materialization

For a migrated family, materialization consumes the frozen history subject,
positive occurrences, checked negative occurrences, complete locus/candidate
populations, and query context. It does not consult operations, source
statutes, compile-time absence contexts, target or migration resolvers, raw
source, an oracle, or rendered text.

Every requested locus receives one total outcome:

```text
positive state selected
explicitly absent
no state at query
out of scope
ambiguous positive-negative collision
ambiguous equal rank
history subject unavailable
history subject contradicted
```

`ExplicitlyAbsent` requires exactly one checked negative occurrence covering
the query instant and context. `NoStateAtQuery` means the exact frozen history
supplies neither a positive nor a negative occurrence. It does not mean
repealed. Missing horizon or population closure yields unavailable, not clean
absence.

After a family cuts over, its query-time operation/source/compile
revalidation, migration-based absence inference, `absence_admitted` semantic
branch, and null-content ownership test are deleted in the same reviewed
change. `TombstoneRecord` remains a one-way diagnostic or compatibility
projection from selected legal absence.

## 9. Temporary expiry, rebirth, and reassignment

Temporary expiry never creates a permanent-repeal negative region. It may
restore a positive background occupant, reveal a negative region that already
existed beneath the overlay, or yield no-state/unavailable when the background
is not closed. It does not close the underlying incarnation.

A new checked assignment at a previously vacant address closes the address
gap and establishes a new positive occupant. When identity is qualified, a
same-address reenactment establishes a new incarnation unless an exact checked
relation proves otherwise. The old closure stays terminal.

Move and renumber may end one assignment and begin another without closing an
incarnation. Their occupancy consequence depends on checked topology and
assignment facts; action-name matching cannot decide it.

Same-instant repeal and reenactment require explicit lawful precedence or an
atomic reassignment relation. Otherwise the conflict is withheld. A
zero-length negative interval is not invented for accounting convenience.

## 10. Complete accounting and independent checking

Every applied or potentially negative-producing transition reaches one
produced address consequence, produced identity-qualified consequence,
withheld, unavailable, or contradicted terminal. Every produced removal has
one closed occupancy consequence. Every checked negative event reaches one
history disposition. Every requested query locus reaches one materialization
outcome.

The transition-consequence checker independently verifies exact prestate
occupancy, exact removal, mutation-boundary containment, after-state vacancy,
topology eligibility, context/instant agreement, roots, rollback, identity
qualification, and denominator conservation. It may share canonical codecs
and typed address/state values. It may not call the parser, target resolver,
transition executor, timeline compiler, materializer, or oracle.

Separate negative-state, history-projection, and materialization checkers
reconstruct their proposition from frozen owned inputs. Reordering, duplicate,
missing, surplus, conflicting, wrong-root, and coherently rehashed tampering
are negative cases. Poisoned source/operation/resolver dependencies must not
affect materialization after family cutover.

## 11. Qualification and cutover programme

### 11.1 Current absence census and real-family qualification

Read-only census every producer and reader of null content, tombstones,
absence-admission contexts, explicit-absence/no-state outcomes, expiry
restoration, shells, repeal outputs, rebirth, migration-based absence, and
post-PIT adjustment. Classify each as structural removal, legal repeal,
temporary expiry, identity closure, address occupancy, history projection,
query selection, topology/publication projection, evidence-only predecessor,
or unresolved.

The census selects one real exact permanent-repeal witness and records its
exact source revision and member occurrence, compiled action, legal instant,
target envelope, immediate positive prestate, and serving PIT omission. It
also records why no shell, descendant, migration, temporary rail,
reassignment, query-time interpretation, or identity inference is involved.
A nearby non-qualifying repeal-like case is mandatory. If no maintained
frontend has such a witness, the family remains unimplemented rather than
being widened.

### 11.2 Frontend-local consequence shadow

For the selected family, add the exact locus subject, immutable opening event,
address-only consequence, complete account, and independent checker in a
frontend-local observation lane. Timeline and materialization remain
unchanged.

### 11.3 Direct transition production

Make the exact repeal transition produce the negative consequence atomically
with its structural result. Delete duplicate post-hoc repeal inference,
null-content reconstruction, and candidate events that could escape rollback.

### 11.4 Closed-state integration

Close the direct successor under the address-only legal-state profile and
independently assemble the same positive/negative partition from its declared
locus population. The roots must agree without reading transition history.
Delete selected-family negative facts from generic attrs, metadata, tombstone
lists, or positive-map complement inference.

### 11.5 Incumbent history projection

Project checked consequences into the one serving timeline owner and reconcile
them in its complete account. Keep null-content versions only for named
compatibility consumers. Qualify parity before selection changes.

### 11.6 Materialization consumer cutover

Make the incumbent materializer select the checked negative occurrence for
the exact family. In the same change, delete the family's query-time
source/operation/compile/migration admission and null-content/tombstone
ownership inference.

### 11.7 Tombstone and publication cleanup

Make every selected-family repeal shell, omission, and inline notice a one-way
projection of selected legal absence. A renderer that needs further
attribution receives it through a projection request/account; publication
failure cannot alter legal state or history.

### 11.8 Identity strengthening

After lineage supplies exact entity, incarnation, and assignment relations,
add the distinct identity-qualified consequence, closure, assignment end, and
checked gap-closing event. Delete any identity claim inferred from an address,
label, or tombstone.

### 11.9 Second-frontend falsifier and Core promotion

Use a maintained second frontend to compare the same exact prestate-positive
target, permanent-repeal meaning, vacancy lifecycle, identity relation,
history projection, and materialization selection. Promote only the proven
shared shape, migrate both producers, and delete their local duplicate
semantic values. Two imports of a first-frontend carrier are not two proofs.

## 12. Scaffold and deletion discipline

The frontend-local shadow exercises one seam: checked transition consequence
for the selected exact permanent-repeal family.

Stop the shadow if it requires source parsing after compilation, target
re-resolution, identity invention, shell/descendant repair, migration,
rebirth, a second history owner, public schema, persistence, or additional
scaffolding chiefly to validate itself.

Bank the census, accounts, checker results, real/synthetic witnesses, and
parity rows as evidence. They grant no replay or serving authority.

Parity requires the checked negative consequence to agree with incumbent
structural results on every qualified positive case, preserve typed
disagreement on every unqualified case, roll back every negative event on
failed attempts, and account the whole declared population.

Replace the shadow only through direct transition production. Delete it when
that producer and its independent checker are serving the exact proposition.
At materialization cutover, delete the migrated predecessor readers and
scaffold-only tests in the same reviewed wave. Generic predecessor machinery
remains only for explicitly unmigrated families.

## 13. Current-surface disposition

| Current surface | Target disposition |
| --- | --- |
| `ProvisionVersion.content=None` | Compatibility projection only; never the negative-state owner. |
| `TimelineAbsenceAdmissionContext` | Delete family by family after checked negative occurrences serve. |
| operation/source/compile absence joins | Transition/history evidence; no query-time authority after cutover. |
| `absence_admitted` | Replace with the selected negative-occurrence relation. |
| `TombstoneRecord` | Rebuildable report or compatibility projection. |
| `EXPLICITLY_ABSENT` | Retain and bind to one exact selected negative region. |
| `NO_STATE_AT_QUERY` | Retain as distinct from legal absence. |
| null-content shell heuristics | Move to exact topology/producer ownership or a typed frontier. |
| temporary-expiry presence account | Retain as migration evidence; never a permanent-negative owner. |
| query-time migration inference | Delete once lineage and negative history supply the exact relation. |
| current B timelines | Retain as the sole serving history owner. |
| `materialize_pit_ex` | Retain while replacing its internal absence source family by family. |
| public tombstone wire fields | Preserve until a separately reviewed outward lifecycle change. |

## 14. Definition of done for the first family

The first family is complete only when one exact permanent-repeal transition
produces one checked address-negative consequence, one negative history
occurrence, one incumbent-history projection, and one selection-only
materialization result, and the corresponding predecessor inference is
deleted.

Completion additionally requires that:

- null content and a missing positive node cannot establish absence;
- temporary expiry cannot create permanent negative state;
- failed and no-write attempts cannot improperly mint events;
- positive and negative occupancy are exclusive and total over the declared
  population;
- materialization distinguishes absence, no state, out of scope, ambiguity,
  and unavailable history;
- the materializer does not interpret source, operations, compile-time
  admission, or migration inference;
- tombstones are one-way projections;
- same-address rebirth closes the gap without reopening the old incarnation;
- no address, ordinal, operation sequence, or Python identity becomes
  intrinsic identity;
- the incumbent history remains the sole serving history; and
- no public schema, persistence system, or portable authority is introduced.
