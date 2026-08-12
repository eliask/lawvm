> **Status (2026-08-11):** Proposed, non-normative implementation plan.
> **Execution overlay:**
> `SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md` §§2, 4, 7, 17 governs the
> executable SM-H1 historical FI adapter, the later SM-C1 currentness/correction
> verticals, and schema graduation. Existing substrate source-history owners
> must be reused; no parallel source-record algebra is authorized.
> **Implementation status:** SM2--SM6 source-history/policy/delta/correction
> owners and a promotion dependency crosswalk are present; SM7 has an external
> expected-universe source-account checker; and the Sweden/SFS frontend now
> exposes a typed, non-authorizing multi-version adapter. Keeper republication,
> extraction revision, and official-corrigendum transitions retain immutable
> manifestations/revisions, total deltas, correction closure, currentness, and
> dependency-directed revalidation evidence. The Sweden crosswalk still
> requires caller-owned source-anchor/corpus commitments; it does not derive
> load-bearing identity from an SFS locator.
> The checker now preserves Sweden's typed multi-version-history blocker in its
> qualification result, so an externally matching one-version fixture cannot
> be reported as a complete source account when the source record advertises
> amendment history. Synthetic qualification covers a keeper-plus-corrigendum
> chain, unresolved corrigendum effect, and amendment-register shortfall.
> The NZ archive now has a bounded real source-history owner for
> `act_public_1908_196`: five retained XML manifestations are bound to typed
> revisions, four append-only generic `source_correction` transitions, an
> independent population/head checker, exact historical selection/currentness,
> and an acquisition-to-substrate crosswalk. The archive facts do not prove
> keeper republication, extraction revision, or an official corrigendum, so the
> owner intentionally claims only evidence-only source-version transitions.
> Official-corrigendum acquisition from a live archive, FI source-account
> qualification, and public schema freeze remain open.
>
> #### SM6 three-vertical production account (2026-08-11)
>
> The Sweden source-history production path now exposes
> `SESourceCorrectionVerticalQualification` from
> `qualify_se_source_history`. It joins every existing correction record to the
> substrate-owned delta assessment, correction-closure witness, and
> dependency-directed invalidation plan. The report has a fixed total vocabulary
> for keeper republication, same-manifestation reviewed extraction revision, and
> official corrigendum; missing/unknown kinds, closure gaps, and missing
> revalidation plans remain typed residuals. The Sweden builder now retains one
> immutable manifestation row while admitting a new extraction revision for the
> exact same manifestation, and still rejects repeated manifestations outside
> that adjacent typed extraction transition.
>
> `tests/test_sweden_source_history.py` drives all three transitions through the
> real version builder, external-account checker, dependency planner, and
> qualification path; it also pins strict missing-extraction rejection and the
> same-byte manifestation negative. The report and strict exception are
> evidence-only (`replay_authorized=False`, `authorizes_mutation=False`). FI
> correction acquisition, live official-corrigendum corpus qualification, and
> SM8 public identity/schema freeze remain open.
>
> The substrate now also exposes a read-only
> `SourceHistoryProductionAdapter` composition seam. It carries the exact
> `SourceHistoryPolicy`, selected source-account head, availability,
> historical checkability, optional independently selected current head and
> typed currentness comparison, plus dependency invalidation plans derived
> from supplied `SourceChange` rows. The Sweden qualification path uses this
> seam; the NZ production adapter now uses it over the local farchive and binds
> the latest XML through the exact acquisition crosswalk. The adapter rejects
> labels/lookalikes and never fabricates a head, currentness result, or
> replay/mutation authority. FI retains its precise missing-owner guards
> because its local artifacts do not provide a matching source-byte history.
> Finland's production replay path now exposes a read-only
> `ReplayResult.source_history_qualification` crosswalk. It retains the
> `ReplayProducts.source_adjudication.commensurability.source_account_head`
> value as a source-head label only; because no durable `SourceAccount` or
> independently supplied expected source universe is carried, the result stays
> `not_computed` and emits typed blockers for the account/head/universe,
> manifestation/unit populations, delta and correction closure, policy,
> historical selection, current-head, and currentness owners. The production
> guard-liveness fixture passes on the pinned FI replay and does not grant
> replay or mutation authority. This is a qualification seam, not source
> history implementation; the blockers remain open until those owners provide
> committed inputs.

**Historical selection/bundle context guard (2026-08-11):** The substrate
production adapter now binds a caller-supplied historical selection to the
exact `SourceHistoryBundle` source-account head, manifestation membership,
revision membership, and correction-event population being checked. A stale or
foreign selection with a matching head is retained as a typed adapter rejection
rather than crossing the source-history waist. The production-path tamper case
is `tests/test_source_history.py::test_production_adapter_rejects_stale_selection_context_for_bundle`.
This is a conservation guard only; it adds no source owner, identity schema,
currentness inference, replay authority, or legal-state mutation.

**Source-account population-head commitment guard (2026-08-12):**
`SourceAccountHead` and the independent source-account checker now commit the
source-record and unit-coordinate populations in addition to events,
manifestations, revisions, deltas, and corrections.  A source record or
coordinate carried by an account can no longer be added, removed, or swapped
while leaving the account head unchanged.  Prefix derivation retains only
rows reachable from the bounded event/correction population, preserving the
historical-head rule.  Guard-liveness is pinned by
`tests/test_source_history.py::test_source_account_head_commits_record_and_coordinate_populations`.
This is source-account conservation evidence only; it does not assert source
authenticity, currentness, replay correctness, or authority.

**Source-account checker result commitment guard (2026-08-12):**
`SourceAccountCheckResult` now commits its status, typed issues, observed head,
and compared universe roots in a checker-owned result root.  The semantic
`valid` predicate requires that root to match the result body, so post-
construction status tampering cannot remain a positive checker result.  The
regression is
`tests/test_source_account_checker.py::test_checker_result_commitment_rejects_post_construction_status_tamper`.
This is a result-accounting guard only: the checker remains independent,
non-authorizing evidence and still has no durable source/currentness owner.

**Exact acquisition/source-manifestation crosswalk (2026-08-11):**
`src/lawvm/substrate/source_acquisition_crosswalk.py` now owns the narrow
crosswalk between the typed acquisition
`core.source_document.extraction.SourceManifestation` and the substrate
`SourceManifestation`.  Admission requires the existing source record parent,
raw-byte digest (including a recomputation over the supplied bytes), locator
value, locator byte count when present, media type, and fetch timestamp to
agree; source-role taxonomies remain carried evidence and are not mapped into
substrate logical kinds.  Mismatches stay as a typed blocked checker result,
and the production `SourceHistoryProductionAdapter` can only carry an admitted
immutable crosswalk through
`build_source_history_production_adapter_from_acquisition`.  The crosswalk is
also required to close over the retained account record/manifestation
population at that production seam.  It is evidence-only
(`replay_authorized=False`, `authorizes_mutation=False`) and
does not assert authenticity, currentness, source policy, or legal authority.
Guard-liveness and negative coverage are in
`tests/test_source_acquisition_crosswalk.py`, including tampered acquisition
bytes, locator/fetch-time drift, and a lookalike input.

> The earlier bounded NZ second-family audit remains in
> `src/lawvm/new_zealand/source_history_qualification.py` for incomplete/local
> version-surface inputs. The real archive owner is
> `src/lawvm/new_zealand/source_history_adapter.py`; it uses
> `data/nz_legislation.farchive` and the five archived XML versions of
> `act_public_1908_196`. Its independent expected universe is committed in
> `tests/test_new_zealand_source_history_adapter.py`, and the production path
> binds the latest XML manifestation through
> `build_source_history_production_adapter_from_acquisition`. It does not infer
> legal effect, authenticity, or currentness from a version date, and it does
> not classify an untyped archive transition as keeper, extraction, or official.
> FI source-account/currentness/correction ownership remains blocked by the
> absence of a matching Finlex source-byte history in the local artifacts.
> **Planning basis:** committed LawVM head `076cc4cd1`; candidate patch
> SHA-256 `50e3c43f80384bcd0121a58e2c3dd0c53ea3168377622907b2a96e48560456d3`,
> designed against `3423de5d7`. This plan does not change existing source ids,
> declare source authenticity, or make a correction event replay authority.
> **Source artifacts:**
> `.tmp/lawvm_source_manifestation_correction_algebra_v1.patch` and its
> companion `.zip` delivery.

# Source Manifestation and Correction — Integration and Delegation Plan

## 1. Decision

LawVM should incorporate the candidate's source-history algebra by evolving the
existing substrate source owner. The important missing capability is a total,
append-only account connecting immutable source observations, stable source-unit
coordinates, versioned readings, correction events, source-policy selection,
historical checkability, currentness, and dependency-directed revalidation.

The design must preserve the distinction between:

```text
raw acquisition manifestation
  != public/substrate source-lineage manifestation
  != stable source-unit coordinate
  != extraction/reading revision
  != correction event
  != legal amendment operation
  != current-source policy result
```

Old bytes and earlier interpretations remain addressable. Corrections append;
they do not overwrite evidence.

## 2. Current owners and phase distinction

- `src/lawvm/substrate/source.py`: public/dossier source record,
  manifestation, unit, bundle version, availability, three correction kinds,
  and coarse delta classification;
- `src/lawvm/core/source_document/extraction.py`: raw bytes and extraction-run
  manifestation used by source-document producers;
- `src/lawvm/core/source_witness.py` and `source_locator.py`: digest/locator
  evidence;
- `src/lawvm/core/source_acquisition.py`: non-executable source admission;
- `src/lawvm/core/source_document/ir.py`: anchored source-document structure,
  separate from replay IR;
- `src/lawvm/finland/corrigendum.py`, `corrigendum_records.py`,
  `corrigendum_proof_projector.py`, and `fi_source_corrections.py`: real FI
  correction parsing, application evidence, unsupported/misapplied lanes, and
  source-correction census;
- `src/lawvm/substrate/checker.py`: source availability, identity, and bundle
  checks;
- `src/lawvm/substrate/selection.py`: legal-state selection rows and typed
  applicability context; it does not own source-world history/currentness;
- `src/lawvm/finland/source_history_qualification.py` and
  `ReplayResult.source_history_qualification`: a read-only FI crosswalk that
  labels the replay checkpoint and reports missing source-history owners; it
  does not construct `SourceAccount`, `SourceAccountHead`, or an expected
  source universe;
- a future/source-owned `SourceSelectionResult` adapter: source-policy result
  with `selected | ambiguous | blocked | uncheckable | invalid` statuses;
- `src/lawvm/core/retraction_taint_projection.py`: query-time taint without
  mutating old truth;
- promotion source witness sets and dependency-head carriers: downstream exact
  subject/dependency binding.

The two current `SourceManifestation` classes are phase-distinct, not license
for a third. The plan adds an explicit crosswalk between acquisition/extraction
and substrate lineage objects.

## 3. Adopt, adapt, bank, reject

| Candidate design | Disposition | LawVM interpretation |
|---|---|---|
| Immutable observations and raw-witness deduplication | Adopt | Changed bytes or observation facts append records; raw byte hash deduplicates payload storage separately. |
| Current source as a policy query | Adopt | No mutable `current=True`; bind exact policy and source-account head. |
| Source-unit coordinate versus revision | Adopt | Stable intrinsic coordinate with versioned extraction/reading revision. |
| Official corrigendum / keeper republication / extraction revision | Adopt through existing types | Only official corrigendum may carry an instrument-witnessed legal-effect rule. |
| Total old/new unit delta | Adopt | Exactly-once `equivalent/replaced/inserted/deleted/split/merged/unclassified`. |
| Full-history correction closure | Adopt | Check every required adjacent manifestation/revision transition, not only latest. |
| Historical checkability versus currentness | Adopt | New publication may supersede current use without invalidating a pinned old bundle. |
| ABA-safe source-account head | Adopt | Same selected membership after intervening history is not exact currentness. |
| Dependency-directed invalidation | Adopt | Derive from changed dimensions/coordinates/effect intervals/dependency graph, never author flags. |
| Candidate manifestation identity formula | Adjudicate/adapt | It conflicts with current identity exclusions; no silent re-key. |
| Dense event sequence and policy vocabulary | Adapt | Add an event envelope/crosswalk without changing old correction ids. |
| Candidate public schema/hash domains | Bank | Freeze only after migration, second implementation, and two source families. |
| Candidate source classes in production | Reject | Would duplicate `substrate.source`. |
| Cleaned correction output replacing raw evidence | Reject | Derived extraction may be cleaned; original bytes/note/event remain. |
| Keeper/extraction correction as legal amendment | Reject | They trigger revalidation, not enacted legal effect. |
| One source-validity badge | Reject | Identity, bytes, authenticity, policy selection, historical checkability, and currentness stay separate. |

## 4. Identity decisions and migration contract

### 4.1 Manifestation versus observation

The candidate makes every observation fact identity-bearing. Current substrate
excludes some keeper hints, availability, and supersession facts. Before code,
decide:

- whether same bytes at the same locator/time are one manifestation or several
  observations of it;
- whether `fetched_at`, locator changes, etag/keeper hints, and availability are
  manifestation identity, observation identity, or append-only event metadata;
- how content deduplication relates to observation identity;
- which identity is public/persisted versus acquisition-local.

No answer is inferred from URL behavior or the candidate. Record the legal/
source reason and compatibility impact.

### 4.2 Source-unit coordinate

Define a stable coordinate from intrinsic source discriminators: jurisdiction/
work, manifestation or source-document unit, source anchor/span, structural
role, language/expression, and construction family as needed. Address label,
row ordinal, DOM index, or parser object identity cannot be the durable key.

### 4.3 Revision identity

Bind a revision to coordinate, extraction/normalization profile, canonical
content/structure commitments, anchor, producer/adjudication basis, and prior
revision relation. A changed reading of the same bytes creates a new revision,
not a mutated old unit.

### 4.4 Required crosswalk

Any identity evolution emits:

```text
old schema/id/root
  -> new coordinate/revision/observation ids
  + mapping reason and source witness
  + semantic-equivalence or non-equivalence result
  + affected bundle/dependency/public consumer inventory
```

Old bundles and roots remain verifiable under their original schema.

## 5. Work stages

### SM0 — Source object, schema, and consumer census

Inventory every source identity, bytes store, locator, witness, manifestation,
unit, bundle, correction, availability, selection/currentness assumption,
dependency head, checker result, and public consumer. Record phase/plane,
identity fields, hash domain, mutability, and authority semantics.

Build an explicit relationship map between acquisition `SourceManifestation`
and substrate `SourceManifestation`. Identify any persisted cleaned source that
cannot re-link to its raw manifestation and correction witness.

Stop if an active lane overwrites old source bytes or uses source admission as
replay permission; repair that boundary before extension.

### SM1 — Identity adjudication and versioned crosswalk

Owner-ratify manifestation/observation, coordinate/revision, event ordering,
availability, and policy identity decisions. Implement only internal projection
and crosswalk carriers first. Recompute neither old ids nor old roots.

Test same bytes/new observation, changed bytes, locator change, metadata-only
change, extraction-only change, anchor-only change, and same-membership ABA.
Remove/qualify any FI adapter hardcoding of official corrigendum
`legal_effect="relates_back"` or `correction_kind="text_fix"`; those are
owner-ratified event fields, not parser defaults. Any untouched-source
comparison uses a typed source coordinate plus a display string, never a bare
address as semantic identity.

### SM2 — Append-only source account

Extend the substrate owner with a typed event envelope/account head for:

- manifestation observation/designation/withdrawal/supersession;
- availability and missing-byte facts;
- source-unit revision designation;
- official/keeper/extraction correction events;
- exact source-policy/currentness/availability heads. Promotion dependency heads,
  execution subjects, transition accounts, legal status, and replay authority
  remain owned by their existing carriers.

Preserve existing correction ids inside the envelope. Validate dense ordering,
reference closure, duplicate/cycle/conflict behavior, and deterministic head
derivation. Conflicting keeper designations remain ambiguity.

### SM3 — Total unit-delta account

Implement exact old/new population reconciliation. Every old and new revision
appears exactly once in a governed relation:

```text
equivalent | replaced | inserted | deleted | split | merged | unclassified
```

Validate cardinality, duplicate ownership, shortfall, surplus, coordinate
continuity, and proof that `equivalent` hides no semantic/structural change.
`unclassified` is a blocking typed residual, not no-change.

Adapt current coarse `SourceDeltaClassification` through a compatibility
projection until consumers migrate; never interpret its optimistic values as a
complete population proof.

### SM4 — Source-policy selection, history closure, and currentness

Implement a source-owned `SourceSelectionResult` for pinned and latest-
designated policies over the append-only account. Return selected bundle/value
plus candidate account, policy root, source-account head, availability,
historical/currentness state, findings, and residuals. Feed its committed
context into legal-state selection through an explicit adapter; do not make
`StateSelectionIndex` interpret source event history or resolve availability by
fixed priority.

Prove every required adjacent changed manifestation/revision edge has exactly
one total delta/correction account. A frozen historical bundle can remain valid
and checkable while not current. Missing retained bytes yields uncheckable, not
invalid. Same membership at a later account head yields
membership-equivalent/history-advanced, not exact current.

### SM5 — Dependency-directed revalidation

Build a typed source-account-to-promotion dependency adapter, then a typed
dependency graph from source coordinate/revision and changed
dimensions to extraction, parsing, candidate operations, replay products,
timelines, certificates, projections, and public claims. Derive the minimal
transitive revalidation closure.

No event may carry a trusted `semantic_change`, `invalidate_everything`, or
`safe_to_reuse` control bit. Unknown dependency ownership blocks/qualifies and
emits the concrete missing edge.

### SM6 — Three real correction verticals

1. Keeper republication: old/new manifestations, exact unit populations, total
   delta, pinned/latest selection, historical bundle currentness.
2. Extraction correction: same raw manifestation, reviewed reading revision,
   exact changed coordinates, dependency-directed revalidation.
3. Official corrigendum: actual instrument and source bytes, old/new units,
   legal-effect classification (`relates_back` versus correction-date or typed
   unresolved), affected legal-state interval, and downstream revalidation
   impact. The correction event never writes replay state directly.

FI cleaned XML remains derived extraction input only. Raw bytes, authorial note,
correction event, before/after unit ids, unsupported patches, and misapplication
reasons remain retained.

### SM7 — Source-account checker and public-claim integration

Extend or add a source-account checker with an independently supplied expected
universe. It verifies source account/event/reference closure,
manifestation/unit/bundle roots, total deltas, selected policy result, historical
checkability, currentness, and availability. Existing pack/manifest checker
coverage is not silently treated as full history proof. Public claims expose
these as separate axes. Source identity/selection/authenticity never implies
source-to-operation correctness or replay authority.

#### FI replay crosswalk evidence (2026-08-11)

The production `ReplayResult.source_history_qualification` property is the
narrow seam for the current FI replay/source-adjudication shape. It preserves
the source-adjudication `source_account_head` as a typed
`SOURCE_ACCOUNT_HEAD_LABEL`, with its evidence path, and reports
`has_durable_source_account=False` and `has_source_universe=False`. The
qualification is therefore `NOT_COMPUTED`, never a synthetic account or
currentness result. Its stable blocker set requires an append-only account and
head, an independently supplied expected universe, exact manifestation/unit
populations, total deltas, correction closure, source policy, historical
selection, current head, and currentness comparison. The production-path test
`tests/test_fi_source_history_qualification.py::test_real_fi_replay_path_reports_missing_source_history_owner`
drives a pinned FI replay through `ReplayResult` and asserts the label,
blockers, and non-authorizing flags; the adapter also rejects a lookalike
input. Durable FI source-account construction, independent universe evidence,
and source-policy/currentness qualification remain open under SM2--SM7.

#### Source-account checker shape guard (2026-08-11)

The shared `check_source_account` seam now preflights every primitive
population and event tuple against the closed typed source-account vocabulary.
A malformed row is retained as `UNSUPPORTED_ROW` evidence and the result is
`UNSUPPORTED` without reconstructing an account head; it cannot crash a
reference-closure walk or disappear through an id filter. This is a
guard-liveness/totality repair only: it does not construct an expected
universe, infer currentness, or grant source/replay/mutation authority. The
production-path regression is
`tests/test_source_account_checker.py::test_checker_rejects_malformed_primitive_population_as_typed_residual`.

#### Source-account checker sequence-density guard (2026-08-11)

The independent `check_source_account` seam now carries the producer
account's dense event-ledger invariant: both the supplied expected universe and
the retained account events emit a typed `EVENT_SEQUENCE` residual for every
missing sequence.  Comparing equally sparse expected/actual maps previously
reported `VERIFIED`, even though `SourceAccount.validate()` correctly retained
`NON_DENSE_SEQUENCE`; the gap was therefore a live checker-boundary
conservation failure.  The repair is evidence-only and non-authorizing: it
does not alter roots, source selection/currentness, replay, or mutation
authority.  Regression coverage is
`tests/test_source_account_checker.py::test_checker_rejects_sparse_event_ledger_even_when_expected_matches`.

The checker also retains duplicate expected event identities as a distinct
`EXPECTED_DUPLICATE` residual before root reconstruction can reject the
duplicate sequence root. This keeps identity duplication visible rather than
collapsing it into an opaque root failure; the witness is
`tests/test_source_account_checker.py::test_checker_retains_duplicate_expected_event_identity`.

#### Historical source-account head prefix binding (2026-08-11)

`derive_source_account_head(account, up_to=...)` now roots only immutable
manifestation/revision/delta/correction rows reachable from typed account
events (or a correction row's own sequence) at or before the requested head.
Future rows carried in a producer's full tuple therefore cannot alter a
pinned historical prefix root. The production adapter also compares the full
live head whenever a supplied selection claims that live sequence, rejecting
cross-account selections with an otherwise matching prefix. This closes the
historical/ABA head-binding gap without inventing sequence numbers for source
rows; malformed missing-event edges remain validation residuals. Regression
coverage is
`tests/test_source_history.py::test_source_account_prefix_head_excludes_future_population_rows`
and the cross-account selection-head rejection tests immediately below it.

#### Unbound current-selection rejection (2026-08-11)

The source-history production adapter now rejects a caller-supplied
`current_selection` when no `current_account` is supplied.  A selection's own
`SourceAccountHead` is not an independent binding: comparing that selection
directly could otherwise report currentness for a foreign account based only
on matching membership and policy fields.  The adapter already requires an
account for historical-bundle currentness; this closes the equivalent
non-bundle path by retaining the input as a typed
`SourceHistoryProductionAdapterError` instead of inferring authority from the
selection.  The guard is source/evidence-only and does not grant replay or
mutation authority.  Regression coverage is
`tests/test_source_history.py::test_production_adapter_rejects_unbound_current_selection`.

#### NZ second-family source-version crosswalk evidence (2026-08-11)

The NZ API/archive lane supplies a materially different publication/version
surface from Sweden: `NZArchivedVersion` retains version-suffix labels and XML
locators, `NZSourceDocument` retains typed history-note witnesses, and
`NZVersionDiff` reports old/new structural changes. The bounded
`qualify_nz_source_history` report projects those facts as evidence only. Its
production source owners do not yet supply substrate `SourceRecord`/
`SourceManifestation`, `SourceUnitCoordinate`/`SourceUnitRevision`, retained
raw-byte commitments, an independently supplied source-account expected
universe/head, total seven-way unit deltas, or keeper/extraction/official
corrigendum events with legal-effect classification. API version-date windows
remain source-version brackets, not effective-date, authenticity, policy, or
currentness facts. The local corpus metadata anchor is
`data/nz/bench_corpus.csv` (`act_public_1957_87`); the focused typed
version-surface fixture is
`tests/test_new_zealand_source_history_qualification.py`. No committed NZ
XML/farchive bytes are available in this worktree, so that fixture does not
claim byte-level source-account qualification; the report is
`BLOCKED_MISSING_OWNER` and carries no replay or mutation authority.

### SM8 — Second source family and schema freeze

The NZ audit is a bounded source-version witness, not a completed second
source-account family. Qualify at least one non-FI keeper/source family with
manifestation/revision/correction owners and materially different
publication/version behavior. Freeze only after both implementations reproduce
vectors, migration/crosswalk readers exist, archival loss is tested, and owner
ratifies public identity/hash/compatibility policy.

## 6. Scaffold controls

| Scaffold | Stop | Bank | Parity/replacement | Delete |
|---|---|---|---|---|
| Candidate source adapter | Needs a third source ontology or starts changing replay | Preserve vectors/delta attacks | Exact crosswalk, event/delta/currentness parity | Remove active adapter after substrate owner consumes fixtures |
| Old/new identity crosswalk | Mapping cannot be total or semantic equivalence is unknown | Preserve unresolved mapping rows | Every persisted consumer resolves or explicitly rejects | Retain crosswalk as long as old artifacts are supported |
| Coarse delta compatibility | Consumer treats it as total proof | Keep old projection read-only | Total delta owner supplies all consumers | Delete optimistic semantic reads after migration |
| FI cleaned-source bridge | Original bytes/note cannot be retained | Bank legal-effect promotion | Derived-clean input is linked to immutable raw/correction account | Remove any path that persists cleaned bytes as sole source |
| Source-selection adapter | It makes `StateSelectionIndex` interpret source history or hides ambiguity by priority | Bank source-policy residuals | `SourceSelectionResult` binds source-account context to legal-state selection | Delete only after one maintained source-selection owner consumes all consumers |
| Dependency-head adapter | It writes legal status or grants replay authority | Bank unknown-edge residuals | Exact source-to-promotion crosswalk and invalidation closure | Retire duplicate semantic reads after dependency owner migrates |
| Source-account checker | It treats pack/manifest checks as full history/delta proof | Preserve incomplete expected universes | Independent source-account checker reproduces roots/deltas | Delete only after a registered checker seam replaces it |

## 7. Delegation map

All lanes pin the same exact base commit. Independent lanes use separate
worktrees; identity/hash and frontend/replay dependencies merge serially.

| Lane | Owned region | Forbidden region | Deliverable |
|---|---|---|---|
| SM-A census/adjudication | source identity/schema/consumer inventory and decision record | production re-keying | phase map and migration contract |
| SM-B substrate ledger | `substrate/source.py`, source account/policy/currentness objects | core IR, tree replay, source-account checker, FI parsing | versioned source history and total delta owner |
| SM-C acquisition crosswalk | source-document extraction/witness/locator adapters | substrate hash decisions and replay | exact raw-to-lineage bindings |
| SM-D FI correction | FI corrigendum records/evidence and three real fixtures | shared identity domains and authority | no-erasure correction verticals |
| SM-E dependency/checker | source-account checker, dependency adapter, and closure | mutation authority and parser meaning | revalidation and independent source-account tamper proof |
| SM-F second frontend | NZ version-surface crosswalk and exact blockers; one distinct source/keeper family with all owners remains open | new shared semantics before evidence | cross-source-family falsification |
| SM-R adversarial review | read-only identity/no-erasure/authority audit | writes | convergence verdict |

Source hash/identity and FI correction-evidence files have one writer and
serialized merges. No lane may edit replay to make a correction fixture pass;
the correction lane retains raw bytes, authorial notes, cleaned output,
unsupported patches, and misapplication findings as linked evidence.

## 8. Test and evidence matrix

Required tests include:

1. same bytes/new observation; changed bytes; locator, timestamp, hint,
   availability, and designation changes;
2. same coordinate/new extraction or anchor; changed coordinate; reordered
   source tree cannot silently change intrinsic identity;
3. duplicate, gap, cycle, unknown event, conflicting designation, and ABA source
   histories;
4. pinned/latest policy, authority conflict, historical-not-current,
   membership-equivalent/history-advanced, and missing-byte uncheckability;
5. all seven delta relations, malformed cardinality, shortfall, surplus,
   duplicate ownership, and semantic change hidden as equivalent;
6. official/keeper/extraction correction legal-effect matrix;
7. real keeper, same-byte extraction, and official corrigendum witnesses;
8. source deletion/loss without reclassifying old evidence as invalid;
9. exact dependency closure and unknown-edge residual; author invalidation flags
   have no control effect;
10. full production-path guard-liveness from acquisition through checker/
    dependent invalidation;
11. strict mode blocks incomplete history/delta/policy/correction accounts while
    preserving all receipts;
12. no-leak: positional ids, cleaned-only bytes, candidate markers, or source
    policy status never reach `LegalAddress`, replay operations, timelines, or
    mutation authority;
13. deterministic ordering/hash-seed and mutated-root tests;
14. frozen real-source and second-family regressions.

## 9. Cross-plan dependencies and escalation

Stable source-unit/revision identities feed canonical operation occurrences,
selection source/account heads, promotion dependencies, CNF witnesses, and
public claim context. None of those consumers may define source identity by
reverse projection.

Owner adjudication is required for manifestation/observation identity,
coordinate/revision fields, event ordering, source-policy precedence,
availability vocabulary, legal-effect timing of official corrigenda, retention/
licensing of historical wrong bytes, identity migration, and public schema
freeze. Unknown legal effect remains a typed frontier.

## 10. Definition of done

Source correction integration is done when one substrate lineage owner and one
explicit acquisition crosswalk exist; all identity changes have total versioned
crosswalks; old bytes/units/bundles remain addressable; source history and unit
deltas are total; pinned/current/checkable/available/authentic axes stay
separate; three real correction verticals and a second source family pass;
dependency invalidation is derived; correction evidence is never erased; all
blocking gaps are live and strict-rejectable; and no source/evidence object
becomes legal amendment or replay authority by proximity.
