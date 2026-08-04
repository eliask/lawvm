# Intrinsic identity, lineage, and temporal-state algebra

> **Status (2026-07-15):** Normative target design; implementation migration required.
> This resolves the architecture questions in
> `LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md` G-TIME-01..10 and D-CORE-04..06.

**Implementation tranche (2026-08-04):** `lawvm.core.provision_identity` now
owns observation-only intrinsic entity, incarnation, version, and
address-assignment carriers, plus a total old→new identity-schema crosswalk
validator. `IdentityLedger.intrinsic_identity_residuals` exposes the existing
FI migration-event population that still lacks an explicit provision-identity
binding. These records do not alter address-keyed replay or grant authority;
the next gate is source-witnessed crosswalk evidence from multiple frontends
before any timeline/projection key migration.

## 1. Design objective

LawVM must distinguish four things that rendered legislation often collapses:

1. the enduring legal entity a provision belongs to;
2. one incarnation of that entity between creation and terminal discontinuity;
3. versions of the incarnation's content/state;
4. addresses assigned to it over time.

An address is not identity. A label is not identity. Text equality is not identity. A node's
position or Python/XML object identity is not identity. Those are observations used to prove an
identity relationship; none may silently decide it.

## 2. Canonical identities

### 2.1 `ProvisionEntityId`

The stable identity of the legal provision concept within one legal work. It is content-addressed
from stable discriminators available at first creation:

- canonical work id;
- source manifestation and source-unit identity creating the provision;
- creation instruction/claim id;
- construction family and semantic discriminator;
- explicit predecessor relationship when the source proves continuity.

It never contains a tree index, row ordinal, memory identity, or discovery counter.

### 2.2 `ProvisionIncarnationId`

An entity may cease and later reappear. An incarnation is a continuous lifecycle interval of an
entity, identified by:

- `entity_id`;
- creation event id;
- terminal event id when closed;
- explicit lineage basis.

Repeal followed by a later insertion at the same address creates a new incarnation unless the
source or an authorized lineage rule proves revival/continuity. Same label, same address, or same
text is insufficient.

### 2.3 `ProvisionVersionId`

A version identifies one state payload of one incarnation:

- incarnation id;
- producing event/op/permit id;
- effective temporal coordinate;
- canonical subtree/state commitment;
- branch and authority regime.

Two byte-identical versions produced by different legal events remain distinct versions, while
their content commitment may be equal.

### 2.4 `AddressAssignmentId`

An address assignment is a versioned relation, not a field on identity:

```text
(incarnation_id, legal_address, valid_interval, branch, assignment_event_id)
```

Moves, renumbers, reparenting, and compartment changes close one assignment and open another.
Address history is derived from these assignments and migration events.

## 3. Lifecycle state algebra

Each incarnation has exactly one lifecycle state for a selected valid-time/branch history:

```text
not_yet_created
contingent
active
suspended
repealed
expired
```

`repealed` and `expired` are terminal for that incarnation unless a typed `revive` event explicitly
opens a successor lifecycle segment. `suspended` retains the incarnation and content but makes it
inapplicable under the modeled legal-state axis. `contingent` carries an unresolved condition and
cannot be projected as unqualified active text.

Presentation placeholders and tombstones are projections of lifecycle state. They are not
additional hidden lifecycle values and cannot delete descendants or lineage.

## 4. Temporal coordinates

Every legal-state event carries separate axes:

- **valid time** — when the event is legally effective/applicable;
- **recorded time** — when LawVM acquired or accepted the fact;
- **source publication time** — when the relevant manifestation was published, if known;
- **branch** — enacted/draft/consultation/other explicit legal branch;
- **authority regime** — deterministic source-only, validated manual claim, reconstructed source,
  or another registered regime.

Recorded/publication time never substitutes for valid time. A missing valid-time fact produces a
contingent/unresolved event; “use publication date” requires a jurisdiction-specific legal rule and
witness.

The minimum portable storage model is bitemporal `(valid interval, recorded interval)` plus branch
and authority regime. Additional jurisdictional dates remain typed frontend facts until their
portable semantics are proven.

## 5. Event vocabulary

Core owns the portable lifecycle/lineage effects:

- `create`
- `change_content`
- `repeal`
- `expire`
- `suspend`
- `resume`
- `revive`
- `assign_address`
- `close_address_assignment`
- `move`
- `renumber`
- `reparent`
- `split`
- `merge`
- `correct_recorded_fact`

Frontends decide which source constructions produce these events. Core never derives them by
rescanning prose.

Every event binds source/claim/permit identity, before-state preconditions, after-state commitment,
effective coordinate, affected incarnation(s), and exact address-assignment changes. Events that
change more than one entity are atomic groups or explicit sets with a group proof.

## 6. Continuity rules

### 6.1 Content replacement

`change_content` creates a new version of the same incarnation when the exact target resolves and
the source action preserves provision continuity. It does not create a new entity merely because
all text changes.

### 6.2 Renumber and move

A proved renumber/move preserves the incarnation, closes the old address assignment, opens the new
one, and emits a migration event. Copy/delete resemblance is not a move proof.

### 6.3 Repeal and reinsertion

Repeal closes the incarnation. Later insertion normally creates a new incarnation. A `revive`
relationship is allowed only when the source explicitly or under an authorized local rule restores
the former provision rather than creating a successor.

### 6.4 Split

One predecessor may produce several successor entities/incarnations. Each successor has a new
identity and a lineage edge from the predecessor with a source-owned allocation claim. Text-span
overlap alone cannot determine allocation.

### 6.5 Merge

Several predecessors may produce one successor. The successor has new identity unless a legal rule
selects one continuing entity. All predecessor edges and lost/retained payload claims are accounted.

### 6.6 Editorial correction

A corrigendum may correct a recorded/source fact without asserting that a later legal event changed
valid state. The frontend must classify corrigendum authority. It cannot be encoded as an ordinary
amendment merely because both change text.

## 7. Address collision algebra

At one selected valid time and branch, at most one active incarnation may own an address unless the
address model explicitly supports a typed multi-occupancy compartment.

Collision cases are distinct:

- native vs migrated destination;
- two migrations to one destination;
- insertion into an occupied address;
- same-label siblings under one parent;
- historical incarnation vs new incarnation at the same address;
- competing branch histories;
- same-moment incompatible events.

The resolver returns a typed collision set. It never chooses by event order, native preference,
lexicographic identity, or last write unless an explicit portable or jurisdictional precedence rule
proves that ordering. A proved loser remains visible in lineage/evidence; it does not vanish.

## 8. Same-moment ordering

The event coordinate is:

```text
(valid_time, legally_proved_precedence, source_sequence_if_semantic)
```

Source sequence is semantic only when the source regime says it is. Document order, parser order,
file order, and database order are not precedence by default.

Events at the same valid time are:

- **commutative** when their declared target/write regions are disjoint;
- **compatible** when an explicit composition rule proves one combined result;
- **ordered** when legal precedence proves an order;
- **conflicting** otherwise, producing competing histories/ambiguity.

The compiler may optimize commutative batches but must prove the write regions disjoint and retain
the same receipts/root under permutation.

## 9. Contingent time and partial knowledge

A temporal fact may be:

- exact date/time;
- interval-bounded;
- condition-dependent;
- event-relative;
- unknown.

Only exact or policy-resolved coordinates enter an unqualified single history. Other facts produce
conditional branches or typed frontiers. Materialization at date `d` returns no unqualified answer
when the chosen state depends on an unresolved condition relevant to `d`.

The system must not collapse “not known to commence” into “never commenced,” nor “no modeled
expiry” into “permanent.” Open-ended claims are bounded by the source acquisition horizon.

## 10. Materialization contract

Materialization is a pure fold over typed events and identity/address assignments. It returns:

```text
MaterializationResult =
    value
  + selected versions/incarnations
  + address assignments
  + lineage/migration proof
  + temporal selection proof
  + authority regime and branch
  + findings/residuals/competing histories
  + coverage
```

It may not:

- rescan source or operation prose;
- use oracle/rendered text to choose a version;
- hide active descendants because a parent renders as repealed;
- collapse competing same-moment histories;
- infer identity from address equality;
- treat a missing event as proof of continuity or permanence.

## 11. Identity-schema migration

Changing an identity algorithm is a public evidence/state migration. Emit:

```text
IdentityCrosswalk(
  old_schema,
  new_schema,
  old_id,
  new_id | unresolved,
  equivalence_status,
  proof_ids,
  affected_projection_ids,
)
```

Allowed statuses are `equivalent`, `split`, `merged`, `not_equivalent`, and `unresolved`. Every old
identity appears exactly once in the crosswalk account; every new identity lists its predecessor
rows. A projection may migrate only after the legal-state/evidence crosswalk exists. Address/text
similarity may propose candidates but cannot validate equivalence.

## 12. Branch and authority orthogonality

Branch answers “which legal hypothetical/history?” Authority regime answers “what proof/source
basis supports this history?” They are independent axes:

- an enacted branch may contain source-only or validated-manual claims;
- a draft branch may be deterministically parsed but is not enacted state;
- a high-authority source does not select a branch;
- a UI branch selection does not upgrade authority.

Every version, event, materialization, certificate, and projection carries or derives both axes.
String fields such as `status=certified` cannot branch control flow in place of typed axes.

## 13. Required algebraic properties

Portable property tests must establish:

- deterministic fold under identical pinned inputs/profile;
- permutation invariance for proved-disjoint same-moment events;
- non-commutativity is detected for overlapping incompatible events;
- address assignment intervals do not overlap for one incarnation/history unless declared;
- one address has at most one active owner per history unless a typed compartment allows more;
- move/renumber preserves incarnation and changes address assignment;
- repeal/reinsert creates distinct incarnations by default;
- same label/text/address cannot forge continuity;
- split/merge conserves predecessor/successor accounting;
- PIT materialization reproduces event checkpoints;
- contingent relevant time prevents an unqualified answer;
- identity crosswalk is total over both old and new populations;
- projection rebuild preserves identity joins without becoming the identity source;
- recorded-time correction does not silently rewrite historical evidence.

Each promoted frontend also needs real witnesses for move, renumber, repeal/reinsert, temporary
expiry, same-label rebirth, and collision where its corpus contains them.

## 14. Migration order

1. Introduce identity/incarnation/version/address-assignment carriers observation-only.
2. Inventory every positional or address-only durable key and classify its plane/consumer.
3. Emit crosswalk candidates without changing current keys.
4. Validate crosswalks on synthetic and real reorder/rebirth/migration witnesses.
5. Make certificates and projections carry both legacy and intrinsic ids.
6. Move timeline/materialization selection to intrinsic ids plus assignments.
7. Flip strict storage/projection gates against positional identities.
8. Remove legacy identity keys only after downstream rebuild/equivalence proof.

This is a tree-wide boundary migration. It requires the full canonical gate and saved corpus
comparison; a superficially unchanged text score does not prove identity correctness.
