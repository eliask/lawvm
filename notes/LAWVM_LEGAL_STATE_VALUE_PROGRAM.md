> **Status (2026-08-24):** Current. Kind: Normative legal-state-value
> subowner. Authority: complete legal-state value, profile, topology,
> component, closure, commitment, equality, and checking contract under
> `LAWVM_SEMANTIC_SPINE.md`. Owner: LawVM semantic architecture. Review base:
> `cf570fa8fc2e475d78676f5af1cf89cb2466a02c`. Successor: none.

# LawVM legal-state value programme

## 0. Owned proposition and boundary

The legal-state owner answers one question:

> Given one exact work expression and one closed legal-state value profile,
> what complete immutable legal value exists, or why can no complete value be
> produced?

The answer is one nominal closure outcome:

```text
LegalStateProduced
LegalStateWithheld
LegalStateUnavailable
LegalStateContradicted
```

Only `LegalStateProduced` contains a `LegalStateValue`. A partial tree with a
warning is not a produced state.

This owner closes legal value. It does not:

- select or read source manifestations;
- interpret source language or build the source-to-legal crosswalk;
- plan legal instants, waves, branches, scenarios, or precedence;
- bind or execute operations;
- establish provision continuity or invent negative facts;
- own lineage-event, negative-event, or serving-history order;
- repair a materialized value from source, operation, oracle, or rendered
  text; or
- define publication, persistence, cache, or artifact identity.

Upstream owners provide checked legal contributions, current identity facts,
active legal-negative facts, and exact context. This owner verifies that their
state components form one closed value under one declared profile.

`IRNode` remains the immutable tree primitive during migration. It is not by
itself the complete legal-state proposition: `IRNode.attrs` and
`IRStatute.metadata` still mix legal, source, evidence, operation, workspace,
and publication facts.

## 1. Legal value is not a qualified history head

### 1.1 Value domain

`LegalStateValueDomain` binds only the facts required to interpret value
equality:

```text
exact work reference
exact authentic expression/language reference
legal-state value profile reference
legal-node schema reference
legal-compartment profile reference
value-domain root
```

Work and expression belong in the value domain so equal text from distinct
works or authentic expressions does not become the same state subject by
accident.

The value domain excludes:

```text
legal instant or wave
predecessor or origin head
branch or scenario
state-divergent authority context
producer, checker, or seal identity
publication profile
```

### 1.2 Qualified history context

History owns a separate `QualifiedLegalStateHead`:

```text
legal-state value reference/root
predecessor qualified head or declared origin
legal instant and wave boundary
branch or scenario context
state-divergent authority/applicability context
qualified-head profile and root
```

Two branches may share an equal legal value while retaining distinct history
heads. Observing the same value at a later instant, adding evidence, changing a
publication profile, or making the value a predecessor does not change its
value root.

Applicability has exactly one owner for each profile. If applicability changes
the legal value, the state profile owns a closed applicability component. If
it selects among already-qualified values, the history head or query owns it.
An optional string or absent field may not decide between those meanings.

## 2. Closed profile progression

A profile fixes the complete component product, closure laws, canonical
ordering, and commitment recipe. Unknown or unavailable required components
prevent a positive result. Empty strings, `None`, or empty mappings may not
mean alternately outside-profile, unsupported, unavailable, and forgotten.

### 2.1 Observation profile

`LegacyPositiveTreeObservationProfile` may commit a typed projection of the
incumbent positive tree and migrated state components for comparison. It is
not a complete legal state and cannot feed a serving consumer merely because
its root is stable or its checker passes.

### 2.2 Address-closed V1

`AddressClosedLegalStateProfileV1` requires:

- a complete work-expression compartment population;
- a closed positive legal forest and legal topology;
- every normative state component required by the profile;
- a finite declared address-locus universe;
- a positive-or-explicit-negative occupancy partition;
- exact same-state addressability and snapshot semantics;
- an explicit `IdentityOutsideProfile` variant; and
- exclusion of source, evidence, publication, workspace, cache, and artifact
  facts.

V1 may use exact legal addresses and state-local references. It makes no
provision-entity, incarnation-continuity, or cross-state identity claim.

### 2.3 Identity-closed V2

`IdentityClosedLegalStateProfileV2` adds a checked
`LegalIdentityStateValue`, complete subject outcomes over the declared locus
set, active address assignments and occupancy, profile-required incarnation
lifecycle, and state-owned semantic version-occurrence relations.

V2 receives a new profile and root. A V1 root is never reinterpreted as if it
had committed identity. The identity owner establishes the relations; this
owner only closes the checked current component into the value.

Later profiles are added only when a maintained owner proves a different
legal-value proposition. A body fragment, enacted-but-not-in-force corpus,
territory-specific state, or scenario state must name its exact domain and
cannot masquerade as a complete default statute.

## 3. Whole-work positive legal value

### 3.1 Closed legal forest

A complete work is a closed legal forest, not an arbitrary root node:

```text
PositiveLegalForest
  exact compartment population
  one terminal per declared compartment
  included legal compartments
  ordered legal roots within each compartment
  positive-forest root
```

Compartments are legal address-space roots, such as a body, supplement,
schedule, or annex under the selected profile. The profile owns their allowed
vocabulary and order. Core does not infer a compartment from a publisher
wrapper, leaf kind, renderer behavior, or source filename.

An unresolved declared attachment prevents complete whole-work production. A
body-only result is a different scoped proposition, not a complete state with
a warning.

### 3.2 Legal node core and topology

A legal node contains only state semantics:

```text
exact legal node kind
legal label or number where legally part of the node
legal text under a closed text-presence algebra
node-kind-compatible body/component reference
ordered legal child population
```

Source spans and `eId` values, parser findings, cleanup rules, operation
selectors, recovery flags, workspace handles, oracle status, and publication
hints are excluded.

Profile-specific supersession: for the Finnish legal-state profile, the owner
ruling of 2026-11-06

supersedes the `eId` exclusion. Element identifiers are meaning-bearing there
and stay in the value, and the address-closed V1 attr profile
(`ADDRESS_CLOSED_ATTR_DISPOSITIONS_V1`) commits them with the restriction
dates. The other exclusions stand. Presentational attrs are projection
evidence outside the value when the profile classifies them: a
`lawvm_source_inline_tags` record whose every tag is presentational (`b`,
`em`, `i`, `strong`, `u`); a record naming `sub`, `sup`, `span` (whose source
class the record drops) or another tag withholds the value. The address-closed
profile does not treat the key `class` as projection evidence. Any `class`
string is unclassified and withholds the closure. The Finnish checked-base
caller applies the existing classifier (`_presentational_attribute_value`)
before that close. A CALS table-ruling value it already admits on `table`,
`tr`, `td`, or `th` is removed from the node passed to core, so the value
root matches the same node without that attribute, and the caller keeps the
value beside the closure. Core does not import Finland and does not copy the
token list. `class="omission"` and `class="corrigendum"` stay on the node and
are not projection. The Finnish scope still admits a `class` only as those
CALS tokens, and the provisions-wrapper caption only as the witnessed
publisher caption. The inline-tag record is
a V1 acceptance-set change of one key: it was unclassified and withheld every
forest carrying it, and V1 admits it as projection evidence under the
same profile id, so no V1 root changes. Acceptance r3 drops `class` from the
admitted projection set. Admitted legal attrs are unchanged, so the profile
id in the value root stays. The acceptance revision is
`ADDRESS_CLOSED_ATTR_ACCEPTANCE_V1`, and the Finnish base adapter's persisted
closure refusal binds it with the profile id. Frontier: the generic
`AddressClosedClosureUnavailable` carries no acceptance revision, so any other
route that persists a closure refusal must bind the revision itself.

For V1, legal topology is an ordered forest of declared legal loci, not merely
the current parent-child shape of positive nodes. It owns compartments, loci,
parent relations, complete ordered child-locus populations, and positive node
assignments separately from explicit-negative occupancy. A locus may remain
after its positive occupant is removed; removing the occupant and retiring the
locus are different transition consequences. The detailed owner is
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md).

Derived address indexes, parent navigation, subtree intervals, and compartment
prefix partitions are recomputable projections. They may accelerate a
consumer but cannot rival the topology value as semantic owner.

Sibling order is state only where the profile says legal order is meaningful.
Source order may support it through a checked upstream relation. Publication
order, dictionary insertion, worker completion, filesystem order, and sorting
for hash convenience cannot decide it.

### 3.3 State-local references

Before portable provision identity exists, exact same-state joins use a
nominal `StateLocalNodeRef` binding:

```text
value-domain reference
compartment reference
canonical legal locus/path, with duplicate occurrence coordinate if needed
exact node-core or subtree commitment
state-local-reference root
```

It means only that this locator dereferences uniquely inside the exact value
being constructed or checked. It does not claim the same provision through
time, the same source occurrence, or the same timeline occurrence. The value
commits the reference and its assignment; the checker proves unique
dereference. No retained cross-state relation may use it as identity.

## 4. Closed normative state components

Legally meaningful facets cannot remain in an open `attrs` bag. The selected
profile composes a closed nominal product, initially including only separately
qualified families such as normative table geometry and active legal-negative
state.

This is not a generic `Mapping[str, Any]`, universal facet tuple,
`NodeMetadata`, or plugin registry. Each component family owns:

- one exact proposition and nominal value/account;
- a complete declared population;
- state-local subject references;
- a canonical encoding and domain-separated root;
- constructor invariants and an independent checker; and
- same-wave deletion of the predecessor semantic owner when it serves.

The profile fixes the component set and composition recipe. Unknown component
families are rejected rather than ignored.

A state-local component table is valid only when it is included in the same
state root, every key uniquely dereferences in the same forest, it asserts no
cross-state continuity, its subject relation is independently checked, and no
second attr or node-body owner remains for the same serving family.

After at least two materially different component families serve, the project
may decide whether a closed legal-node-body sum gives a clearer single owner.
The current attr taxonomy is not authority to freeze that ontology early.

## 5. Legal topology and the plane firewall

Three topologies stay distinct:

```text
source topology       evidence about the source representation
legal topology        a component of legal state
publication topology  a one-way rendering of checked state
```

Source nesting or a publisher wrapper may propose a legal relation only
through the upstream source-to-legal owner. A state builder cannot copy the
source tree wholesale and call its shape legal.

Publication may introduce navigation wrappers, display groups, repealed
shells, synthesized headings, and layout structure under a checked projection
account. Those objects do not enter state equality and may not be read back as
legal parents or occupancy.

A synthesized legal ancestor shell is permitted only when a named legal-state
construction rule proves the required ancestor and commits it in the legal
topology. A renderer convenience is not that proof.

The exact source-topology population, total source-to-legal relation, ordered
locus-forest closure, action-specific topology consequences, one-way current
`LegalAddress` projection, topology-consuming materialization, and publication
wrapper rules are specified by
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md). This state
owner composes the checked topology root; it does not rerun those producers.

## 6. Finite occupancy and active negative state

A missing positive map entry proves nothing. Each closed profile declares a
finite `LegalLocusUniverse`; for every produced address-closed state:

```text
declared loci = positively occupied disjoint-union explicitly negative
```

Every declared locus has exactly one side of the partition, and no locus is
both positive and negative in the same exact context. An unresolved,
unavailable, or contradicted required locus prevents `LegalStateProduced`; it
does not disappear from the account or enter an invented negative complement.

The value contains active current negative facts only. Negative opening and
closing events remain in negative history. Address vacancy and incarnation
closure remain distinct: V1 can commit a checked address-locus vacancy without
claiming that an unidentified incarnation has closed.

Every legal or structural removal from the declared occupancy domain has a
typed consequence—negative region opened, checked reassignment, locus retired,
unavailable, or contradicted. Only an upstream checked consequence may alter
the state partition. Temporary expiry, visibility overlays, tombstones, and
publication stubs do not create permanent legal-negative state.

The detailed transition-created negative-state contract is
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md).

## 7. Current identity state

Identity joins a value only through a profile-required checked component. V1
uses the nominal `IdentityOutsideProfile` variant rather than a blank root.
V2 may contain:

```text
established, imported, or unresolved subject outcomes
active lifecycle state required by the profile
active address assignments and occupancy
current semantic version-occurrence relations
```

It excludes lineage-event and assignment-event history. An address, tree
path, label, `eId`, ordinal, text digest, or state-local reference does not
establish identity. The relation-first owner and migration rules are
[IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md).

## 8. Commitment and equality

### 8.1 Named roots

The profile defines domain-separated commitments:

```text
PositiveLegalForestRoot
LegalContentRoot
LegalTopologyRoot
LegalFacetStateRoot
LegalLocusUniverseRoot
LegalNegativeStateRoot
LegalIdentityStateRoot          # V2 only
LegalApplicabilityStateRoot     # only when value-owned
LegalStateValueRoot
QualifiedStateHeadRoot
StateComputationRoot
StateCheckRoot
PublicationProjectionRoot
RetainedArtifactRoot
```

Not every subroot needs a separately retained object. The names preserve
distinct equality questions and permit checked migration.

`LegalStateValueRoot` commits the exact value domain, compartment population,
positive forest, legal content and topology, closed normative components,
locus universe, active negative state, and profile-declared identity and
applicability variants. The canonical body does not contain its own root.

It excludes source manifestation/revision/bytes/span identity and evidence,
source topology, parser and recovery findings, operations and transition
receipts, predecessor/time/branch, lineage and negative event history,
coverage and assurance, oracle agreement, publication state, workspaces,
caches, retention codecs, and artifact bytes.

### 8.2 Named equality relations

Callers select the equality they need:

```text
same_legal_representation
same_legal_content
same_legal_topology
same_address_closed_state
same_identity_closed_state
same_qualified_history_head
same_state_computation
same_retained_artifact
```

Default dataclass equality is not a substitute. Two roots are comparable only
under the same domain, schema, profile, and recipe.

Canonical ordering is profile-owned. Compartments use declared order, legal
children preserve legal order, and component assignments/loci/identity
relations use their canonical typed encodings. Python object identity,
allocation order, source list position, worker completion, and mapping order
never affect a root.

### 8.3 Incumbent roots

Current roots retain their historical propositions:

| Current surface | Honest proposition and disposition |
| --- | --- |
| `irnode_content_hash` or text fingerprint | A selected content fingerprint; never complete legal-state equality. |
| `structural_subtree_hash` | An attrs-blind structure/text trace commitment used by exact receipts; not a facet-aware state root. |
| `canonical_state_head(IRNode | IRStatute)` | A full generic IR JSON snapshot root including attrs/metadata; freeze new semantic consumers and migrate family by family. |
| `StateHeadCache` | A bounded process-local memo for the legacy root; object identity is operational only. |
| viewer/checkpoint tree roots | Projection or checkpoint commitments joined to state only by a checked one-way relation. |

No incumbent hash is redefined in place. Introduce a new domain-separated
root, crosswalk exact consumers, then rename or retire the predecessor claim.

The serving timeline's incumbent final-version root still commits
`irnode_content_hash`; it therefore omits IR attrs and structure when flattened
text is unchanged. The current timeline-output owner assigns this text-only
fingerprint limitation and its omitted `attrs` and `structure` dimensions to
this program; see
[LAWVM_TIMELINE_OUTPUT_CONTRACT.md](LAWVM_TIMELINE_OUTPUT_CONTRACT.md). The
current fingerprint remains inside the frozen output roots, but does not
establish `LegalStateValue` or resolve the later structural-value work.
Enrichment admission and changed-field accounting use the full canonical IR
projection independently of that incumbent identity limitation.

## 9. Closure computation and independent checking

The proposition uses nominal lifecycle roles rather than a universal result
bag:

```text
LegalStateClosureClaim
LegalStateProducerRecord
LegalStateClosureComputation
  outcome: LegalStateClosureOutcome
  account: LegalStateClosureAccount
LegalStateComputationRef
LegalStateCheckResult
CheckedLegalStateComputation
```

The claim binds the exact domain, profile, complete declared component
populations, upstream checked value references, dependency-role bindings, and
construction policy. The computation account conserves every declared legal
occurrence, compartment, component candidate, locus, rejection, unresolved
fact, and terminal. Evidence and residuals belong in the account, not in the
value root.

The producer validates carrier shape, profile closure, kind/body congruence,
unique local references, topology/population invariants, and canonical
encoding before returning a private candidate. Validation may reject; it may
not repair.

The independent checker verifies at least:

1. claim, value-domain, profile, and dependency binding;
2. population equality and one terminal per declared member;
3. compartment, forest, containment, and order closure;
4. unique state-local dereference and node/component congruence;
5. every migrated component's invariant, including normative table geometry;
6. the locus-universe positive/negative disjoint-union law;
7. identity/applicability relations when required;
8. exclusion of source, evidence, publication, and workspace facts;
9. every canonical component and value root; and
10. account conservation and outcome consistency.

It may share nominal state types, canonical scalar/collection codecs, hash
primitives, domain separators, and declarative profile/invariant
specifications. It must not import or call a source parser, source-to-legal
elaborator, operation lowerer, planner, target resolver, admission gate,
transition dispatcher, serving timeline compiler, serving materializer,
oracle, or renderer. Calling the producer again is not an independent check.

A passed check creates an assurance wrapper. It grants no mutation authority,
does not alter the legal value, and is not automatically a retained artifact.

## 10. Four production modes, one value proposition

The same profile/value root can arise from four nominal computations:

- **Imported snapshot closure** consumes checked imported legal contributions
  at one exact supplied horizon and preserves prehistory/identity nonclaims.
- **Genesis construction** consumes a planner-closed genesis wave and never
  represents enactment as fabricated amendment operations.
- **Transition successor closure** validates a private candidate produced by
  one admitted atomic transition.
- **Materialization assembly closure** composes an exact checked base value and
  total selected-state cut without re-executing operations.

The producers keep distinct accounts because their derivations differ. State
value equality does not depend on production mode.

A scenario value is an ordinary transition successor under a branch- or
scenario-qualified history context. It is not a fifth state-construction mode,
and scenario qualification does not enter the value root unless a separately
declared profile proves it changes legal value.

Base-origin ownership is detailed in
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md), and selected-state
assembly in
[LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md).

## 11. Transition, history, and materialization laws

The exact upstream mutation contract is
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md),
and its plan-bound subject is owned by
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md).
The transition produces every profile-required state component atomically;
this owner closes that checked component product into one value without
re-executing the operation.

An exact transition starts from one checked prestate value/root and may return
one private successor candidate. Static closure proves that candidate is a
valid value. A separate relation checker proves that the before/after change
matches the admitted operation, binding, write footprint, identity/occupancy
consequences, and receipt. Either proof cannot substitute for the other.

Content, topology, active negative state, and profile-required identity state
commit atomically. One component may not land and be patched later.

Each topology-relevant action family returns the closed consequence required
by [LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md). A
whole-node replacement must declare topology preservation or complete-subtree
replacement; permanent repeal must distinguish retained vacant loci from
retired loci. Apply-time tree shape cannot choose the consequence silently.

History qualifies the checked value through `QualifiedLegalStateHead`; it does
not inject time or branch into the value root. Materialization selects already
owned facts and closes the same value proposition. For the same exact domain
and profile:

```text
direct checked state value root == materialized checked state value root
```

Different profiles or scopes are compared through an explicit checked
relation, not raw root equality.

No stage after the selected-state cut may clean legal text, promote legal
topology, infer sparse ownership, reconstruct lineage, admit absence, or use
an oracle to repair the candidate. A missing prerequisite yields a
non-positive materialization or state outcome.

## 12. First bounded migration: UK normative table geometry

The current head already contains the observation-only geometry owner and an
independent checker:

- `src/lawvm/uk_legislation/normative_table_geometry.py` types table, row,
  column, cell, span, explicit-empty-slot, ownership, association, and root;
- `src/lawvm/uk_legislation/normative_table_geometry_checker.py` independently
  expands bounded rectangles, checks total coordinate ownership, and
  recomputes the root; and
- `src/lawvm/uk_legislation/timeline_invariants_probe.py` emits non-authorizing
  before/after observations.

Those objects explicitly carry no replay authority. The incumbent
`replay_table_geometry.py` remains the serving replay helper, so observation
existence is not a cutover. The observation adapter still reads raw IR attrs
and text. Its checker proves bounded normalized rectangle ownership and root
recomputation; it does not prove source normalization, complete legal
candidate population, header legal authority, value-domain/profile binding,
state-local references, component-account totality, or serving-consumer
correspondence.

The next bounded proof has two propositions. First, qualify one exact
UK-local nearest-owner table family as a closed state component. Second, route
one named maintained state-affecting consumer through that checked value and
delete its raw-attrs interpretation. Qualification alone is not cutover.

The family denominator must be independent of successful parsing. Every
selected table, nearest-owned row, and nearest-owned cell occurrence receives
one terminal. Nested tables establish separate subjects; an inner row cannot
leak into the outer table merely because a descendant traversal visits it.
Empty rows, explicit empty slots, spanned/contextual occupancy, malformed
geometry, unsupported members, and unavailable members stay in the account.
An in-family malformed or unavailable occurrence withholds the complete value
unless the exact profile gives it a terminal legal semantics.

The qualified component binds one exact legal-structure value root and one
UK-local family profile. Its table/row/cell coordinates are snapshot-local
legal-structure locators under that root, not source identifiers, list
positions, provision identity, cross-revision table identity, incarnation
identity, or lineage. The existing observation identifiers remain evidence
until this correspondence is proved.

Keep three commitments distinct:

```text
geometry value root
  exact legal-structure subject + family profile + canonical legal geometry

geometry account root
  declared occurrences + every terminal + evidence + findings + parity

geometry check root
  independently enumerated population + expected value + mismatches
```

Source identifiers, raw attr names, parser rules, findings, checker identity,
and publication layout do not enter the geometry value root merely because
they assist the observation or join.

The qualification and cutover sequence is:

1. name the exact table family, legal-structure subject, every geometry attr
   producer/reader, one incumbent state-affecting helper, one direct maintained
   consumer, and the predecessor deletion set;
2. enumerate the complete nearest-table/nearest-row occurrence population
   independently of the production observation builder;
3. compare the current observation and independent checker with that complete
   population and with the incumbent helper for membership, ownership,
   effective columns, occupancy, and every failure terminal;
4. produce a value only on population totality, unique ownership, checker
   agreement, incumbent-helper parity, and no blocking in-family terminal;
5. bind the checked value to the exact legal-structure root and shadow the
   selected consumer without source XML or attrs fallback;
6. prove value, account, order, failure, and deterministic-root parity on real
   and adversarial witnesses; and
7. switch that consumer, delete its selected attr reads and fallback/helper
   branches, and add a guard preventing their return.

The strongest falsifiers are dual legal ownership across outer and nested
tables, a serving result that cannot be represented without mutable attrs or
parser object identity, geometry inseparable from publication layout for the
selected proposition, or the absence of any maintained state-affecting
consumer. The last result leaves the family observation-only; it does not
justify manufacturing a consumer.

Only after the direct family is qualified may its geometry root enter an
address-closed state component. The pilot does not establish complete UK
state, generic table semantics, Finland PDF-layout semantics, portable table
identity, serving materialization, public schema, persistence, or authority.

## 13. Falsifiers and migration gates

The design is false or incomplete if any of these is possible:

- two equal value roots differ in a profile-owned legal fact;
- branch, instant, evidence, checker, publication, or codec changes value
  equality without a legal-value change;
- a required compartment or locus disappears while production remains
  positive;
- source or publication topology becomes legal topology without a checked
  relation;
- an open attr key enters state because it was merely preserved;
- a local node reference survives as cross-state identity;
- a locus is both positive and negative, or absence is inferred from a missing
  positive row;
- a V1 root is later treated as identity-bearing;
- a checker depends on the producer's parser, executor, materializer, or
  filtered candidate set;
- direct and materialized roots disagree for the same exact profile without a
  typed contradiction;
- a migrated family keeps two serving semantic owners; or
- an old generic IR root silently changes meaning.

Every serving-family migration requires synthetic positive, negative,
ambiguity, incomplete-population, wrong-profile, mutated-root, ordering, and
checker-independence tests; a real motivating witness and nearby negative;
full production-path guard liveness; direct-versus-materialized parity where
applicable; and same-wave predecessor deletion.

This programme grants no serving cutover, legal authority, public or retained
state schema, B-to-C decision, complete jurisdiction claim, or Core promotion
for a frontend-local component. Those require separate implementation,
qualification, review, and consumer evidence.
