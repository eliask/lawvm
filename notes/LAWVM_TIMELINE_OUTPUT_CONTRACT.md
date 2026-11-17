> **Status (2026-11-07):** Current. Kind: Normative implementation contract.
> Authority: the raw ops-first timeline-output freeze. Owner: LawVM Core
> timeline output. Review base: current implementation. Successor:
> none.

# LawVM timeline-output contract

This document is the single current owner of the bounded raw timeline-output
freeze. The broader phase ordering remains owned by
[LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md), and the general pipeline
vocabulary remains owned by
[LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md). Those documents link
here for this proposition and do not restate its implementation contract.

## 1. Frozen proposition and serving scope

The frozen proposition is the exact detached output of the raw ops-first
compile performed by `compile_timelines_ex` and finished once by
`TimelineMapWorkspace.finish`. It consists of:

- the detached serving value-map primitive;
- the intrinsic output-occurrence-to-placement relation;
- the complete output-account primitive; and
- an inventory containing one schema, profile, canonical preimage, and root
  for each of those three domains.

The proposition is complete only when its declared input denominator, producer
terminals, outputs, transformations, writer-coordinate receipts,
reconciliation receipts, standalone planning inputs and terminals, residuals,
coverage, and final placements are mutually consistent. A bare timeline map or
one root is not this proposition.

The map returned by `compile_timelines`, and the `timelines` field returned by
`compile_timelines_ex`, are the serving projection of this exact finished
product. The current public timeline JSON export and L2 transition sidecar are
projections outside the private frozen-product shape and remain byte-shape
compatible.

### Required parent compilation and receiving

`compile_verified_parent_timelines` consumes admitted complete ordinary or
checked parent history and separately retained parent receiving input. A
singular checked-transition account is not complete parent custody. It returns
`VerifiedTimelineCompilation` directly from the actual finish, without
constructing `TimelineCompilationResult`. The required result retains its
admitted history, complete influence, actual execution history, compile-owned
absence context, issues, optional observation plan, and original-to-finish binding. Its
map and frozen product are projections of that finish.

The required parent entry checks its original/compiler history at the
prewrite boundary and passes that exact admitted mode, canonical projection,
input account and freshly derived complete account directly to the writer.
It does not re-enter the optional-keyword compatibility adapter to repeat that
admission. Direct and legacy entries retain their own compatibility boundary.
This local reuse does not change the independent query receiving checks below.

For checked parent history, that fresh original receiving also checks the exact
composition and separately retained expected population. The same immutable
computation projects that admitted composition without repeating its checker.
The public standalone checked-history projection retains its own fresh owning
check. No supplied agreement or issue tuple qualifies this local reuse.

The execution history retains the actual writer's independently captured complete
input account; its legacy input account is a read-only compatibility projection.
The required result derives both input-account reads from that execution owner
and accepts neither as an independent constructor value. Legacy result returns
project the same actual complete account while keeping their explicit fields.
The execution history also retains
operation/event tuples, one actual consumed plan, and one flat returned outcome
per original occurrence. Each outcome directly retains its input reference,
consumed plan witness, actual named binding and immediate target timeline or
absence, output deltas, and returned failure/event evidence. Binding work and
version seeding are private computations; no binding/work/seed account chain is
retained. After checking original populations, closed outcomes and own-primary
joins, the modern query passes all actual returned version deltas directly to
snapshot ownership. It constructs no serving-index item or account and retains
no index cache. This local tuple preserves exact landed versions, addresses and
multiplicity, including nonwinning/future positive facts. Ownership is named
from those retained versions with the existing codec; collisions remain
unresolved and cannot be replaced by classification of a final copy.
Detailed zero/failure outcomes stay in the execution owner. Deltas have no
execution-history or diagnostic backlink, and their emptiness proves no legal
absence. Raw PIT accepts either these deltas or its explicit legacy index,
including when the supplied delta tuple is empty; the two inputs cannot be mixed.
Legacy result and materializer APIs retain their explicit diagnostic/index
compatibility projection over that same owner; the modern serving route does
not construct it.

Fold diagnostic attribution remains raw run-local evidence. The old frozen
profiles do not commit that diagnostic population or its exact message text,
and agreement with the result's issue tuple is not independent provenance.
Importing a required compilation does not promote those raw diagnostics to
checked actual-returned evidence. They do not enter the modern serving view
or decide serving eligibility. Constructor-failure records are checked for
consistency with the original action and payload condition, and with the issue
kind and source. Outside the qualified append-only family below, the reported
failure address is checked only for internal consistency with the candidate's
write address. Its address, prestate and actual early-exit order remain raw
run-local attribution and do not enter the serving view. Only the qualified
family independently binds those facts to the original inputs and reconstructed
trace. Event exclusion is checked against original source authority, and event
applications against the owning finished application facts, independently of
diagnostic tokens.

`materialize_verified_parent_pit_ex` receives the separately retained original
again. It recomputes original-input, frozen-product, parent-receiving,
history-output and parent-output checks, plus complete execution occurrence and
landing/enrichment joins. Typed producer, output and enrichment populations
must match the independently verified frozen sections. Each actual returned
delta joins its own producer's unique primary initial value; membership at the
same address is insufficient. A constructor check alone does not admit the result.
Finished serving and produced-version projections require an exact recorded
digest string that the codec emits verbatim; the independently verified content
root therefore binds the raw cache used by snapshot lookup. Each landed delta's
raw digest must equal its own verified primary's digest before lookup. This
closes coordinated cache aliases as well as non-string keys, without a new
valid-path content hash. The generic intrinsic-version codec keeps its historical
missing-cache fallback and all frozen commitment meanings stay unchanged.
The receiver also checks full original operation source, sequence and legacy
operation id, plus the existing compile-origin and absence-context seals. Those
facts cannot be inferred from the reduced historical intrinsic-version roots.
Each final produced value and actual selector-consumed serving occurrence also
binds its full source and exact integer sequence to its original producer.
Source equality uses its closed canonical encoding, retaining scalar species
such as integer versus boolean that Python value equality would merge.
Independently verified placement coordinates conserve this join with
multiplicity. Base producers retain no source and sequence zero; operation
producers retain their original source and sequence; standalone event producers
retain their original event source and sequence zero. Checked contribution
producers bind each original committed terminal to its canonical contribution
producer, tagged origin, candidate and unique primary output. The original
source/wave/member denominator is received before output filtering, retaining
zero-output terminals and required influences. Each actual primary's role,
subject, full address and initial intrinsic value must match that derivation.
Initial, final and live copies retain source=None, the exact original integer
sequence, honest missing enactment metadata and the original tagged contribution
origin. Expiry/variant enrichment stays at its existing witnessed event owner
and preserves creator metadata. Other unsupported positive producers are refused
rather than assigned default metadata.
The receiving profile accepts no migration placement, scheduler adjustment or
substitute map. Finland uses it for complete ordinary or checked parent
legal-PIT histories that request neither migration nor oracle-reflected
temporary adjustment. Other
projection profiles retain their explicit compatibility route. A refused
required history does not fall back to a permissive compile or map receiver.

Immediate prestates are captured during the actual fold, after preceding
operations and standalone event applications, rather than from an up-front
genesis seed. Independent receiving qualification currently covers the closed
append-only family with canonical base addresses, distinct operation/source-group
keys, one original whole-work fixed-date group commencement per operation,
globally distinct effective dates strictly after the base date, exact node
targets without normalization/alias resolution, no target-version dependency,
migration, addressable payload descendant, detached horizon, standalone writer,
enrichment or transformation. Missing replacement targets and unsupported
facets remain outside this qualification and preserve their actual negative
serving outcomes. Admission examines the complete original population. The
checker derives order and complete plan/event witnesses from separately received
typed originals, then checks exact base and every own-primary value once.
Each retained prestate is an address and boundary reference into one shared
immutable actual append-order target history. The receiver checks that shared
history once and each boundary without expanding older prefixes; it does not
use a prefix of the final chronological map. Unknown or broader trace families
retain exact run-local timeline revision values as compatibility evidence and their
prior serving checks; they do not acquire an imported checked-binding claim.
No old frozen profile is reinterpreted as a prestate or consumed-order commitment.
Checked-parent custody does not broaden that independently qualified prestate
family: an existing unqualified run-local result remains unqualified, including
in a mixed ordinary/contribution history.

This establishes custody of the raw history and preserves unresolved
influence. It does not establish a checked original source, a source-complete
legal query, or an independent selection/composition-cut proof. The existing
three frozen commitment meanings and historical artifact encodings are
unchanged.

The raw-query observation's current supported family still excludes positive
contribution producers. Their complete census remains unsupported evidence;
checked-parent raw custody does not turn it into legal-state eligibility,
checked origin or protected default-serving qualification.

## 2. Complete producer denominator

The denominator is the closed five-arm `TimelineDeclaredProducerPopulation`:

1. base producers;
2. operation producers;
3. temporal-event producers;
4. migration producers; and
5. committed-contribution producers.

It is declared before the first workspace write. Empty arms remain explicit.
Under the current profile, migration and committed-contribution are declared
empty; their presence in the denominator is not a claim that they have a
writer route. Every declared producer has exactly one terminal, including a
zero-output terminal, and every output is charged to one declared producer.
Input occurrence coordinates are accounting coordinates, not provision,
lineage, or output identity.

## 3. Writer boundary and transformation algebra

`TimelineMapWorkspace` is the exclusive writer of the raw ops-first map.
`TimelineMapWorkspace.apply_standalone_event_plan` is the sole standalone-event
write boundary; it consumes a pure, immutable plan produced by
`plan_standalone_temporal_event`. There is no mutable standalone-event
interpreter, external-mutation synchronization route, or compatibility finish
path.

The workspace owns construction-local handles only while it builds one
candidate. Retained output identity is the intrinsic `OutputKey`, producer,
role, subject, address, version commitment, and final placement. Construction
handles and Python object identity do not enter a frozen root or retained
carrier.

The closed transformation algebra is:

- `TimelineOriginInstallationTransformation`;
- `TimelineSuccessorReplacementTransformation`;
- `TimelineSuccessorEnrichmentTransformation`; and
- `TimelineChronologicalResealingTransformation`.

Each transformation is joined to its writer-coordinate receipts. Finish runs
fallible validation over a detached candidate, publishes through one final
workspace state replacement, closes all writers, and returns one
`TimelineMapWorkspaceFinishBundle` containing the detached timelines, the
construction joins needed by the current PIT index, and the frozen product.

## 4. Three root domains

The roots are intentionally distinct and are not aliases:

- **value-map root:** commits the canonical detached serving addresses and
  complete final-version projections in timeline order;
- **occurrence-mapping root:** commits intrinsic output occurrences and their
  exact address/coordinate placements; and
- **output-account root:** commits the complete producer, terminal, output,
  transformation, receipt, reconciliation, planning, residual, and coverage
  account.

The three current domains use their own schema and profile identities. No
deleted complete-index, finalized-map, history-receipt, or legacy-index root is
an alias for any of them. `TimelineVersionIndexAccount` remains a separate PIT
snapshot-ownership compatibility owner and is assembled from the finished map;
it is not a fourth frozen-output root.

## 5. Checker boundary and positive verification

`verify_timeline_frozen_output` is the independent checker. Its finite trust
boundary consists of the frozen product's immutable primitive bytes, root
inventory, the checker's closed grammar and schema/profile constants, its
canonical JSON implementation, and SHA-256. It imports no producer module and
has no compiler, planner, selection, repair, mutation, or replay-authority
capability. Its codec helpers use only built-in string, set and map
operations (species are compared by type identity, never by set membership on
type objects) and the stdlib `json` binding; `collections.abc` is imported for type annotations only.

The checker decodes the three preimages, verifies their closed shapes and
canonical encoding, reconstructs every finite relation and cardinality it
claims, and recomputes all three roots. Importability or test-only execution is
insufficient. The production finish route invokes the checker for every raw
compile and requires an exact `TimelineOutputVerificationAgreement` joining
the product's three roots before the product or serving map is returned or
retained. A typed `TimelineOutputVerificationDisagreement` causes
`TimelineOutputVerificationRefusal`; an unknown result carrier is rejected.
The caller imports the checker; the checker remains import-independent of its
producer.

Positive agreement establishes only the frozen proposition stated here. It
does not make the checker a mutation authority or establish propositions
outside its finite grammar.

## 6. Collision, coalescence, and compatibility decisions

Ordinary intrinsic producers whose typed source-backed facts are
indistinguishable collide. Source order, list position, an allocation handle,
or an invented ordinal cannot distinguish them. True future multiplicity
requires a new typed source-backed carrier and an explicit extension of the
producer and checker grammars.

Coalescence occurs only in a named frontend rule that conserves the complete
input population and records retained and coalesced emissions. Core receives
the resulting closed producer population and refuses an uncoalesced intrinsic
collision; it does not infer coalescence from equal output text.

The current compatibility decisions are:

- **P1.** Finland merges no final timeline candidates. Each same-effect pair
  that a Finland primary lane and an uncovered-recovery lane both emit
  reaches final candidate admission as two rows and Core refuses it as a
  producer collision. The real pairs checked are the four regression parents
  `1963/473`, `1965/219`, `1982/710` and `2009/617`, covering the repeal,
  snapshot-ownership and source-complete scaffold recognizer families.
  Nothing here claims serving-state results for those parents: on the
  current tree they refuse earlier, at parent-composition receiving or
  state-snapshot construction.
- **P2.** Indistinguishable ordinary intrinsic producers collide. True future
  multiplicity requires a new typed source-backed carrier.
- **P3.** The bounded ordinal-bearing serving-address exception is accepted
  for this projection and is not provision or lineage identity.
- **P4.** A frontend coalescence rule is a named, frontend-owned bridge
  outside the Core frozen contract. It conserves its complete input
  population, and it retires with its lane. Core owns collision refusal and
  the conserved typed-account interface. Finland currently has no such rule.

Duplicate-emission frontier: recovery must not re-emit an effect the primary
lane already covers. Otherwise both emissions must carry source-occurrence
evidence, an exact source anchor, sufficient for a separately qualified
merge. Until one of these holds, the affected Finland parents refuse rather
than serve a history row chosen by recognizer.

Historical evidence, not current behaviour: an earlier Finland bridge merged
41 named same-effect pairs (parent, amendment, action, target) by an act-id
manifest. Before deletion, 23 of those pairs, across 13 parents, still
reached the merge. Measured against the same tree with the manifest emptied,
each parent ended in the same refusal before timeline compilation, so that
comparison is not serving-equivalence evidence. The manifest and its merge
rule are deleted. The 41 subjects survive only as a test-side reference.

## 7. Ops-first boundary and no-growth rule

The W1 frozen proposition, five-arm declared-producer population, frozen
value/occurrence/account roots, and verifier agreement cover only the raw
ops-first compile product emitted through `compile_timelines_ex` and
`TimelineMapWorkspace.finish`.

They do not cover the fresh states-first map constructed by
`ingest_uk_snapshots` and consumed by the ordinary UK replay tool. They also do
not cover the copied, scheduler-derived runtime map returned by
`materialize_temporal_write_windows`, which may add temporary versions through
`TemporalScheduleDelta` and is consumed by
`compile_provision_state_runtime`. Neither excluded writer mutates the
maintained raw ops-first workspace map.

No new direct writer may mutate or be routed into the raw ops-first compile map
outside `TimelineMapWorkspace`. Neither excluded map may be represented as
covered by the five-arm raw-output account. Such a change requires focused
adjudication, an exact declared-producer/account extension, a refreshed
consumer and retained-artifact census, checker qualification, and a current
contract change. W1 makes no UK or scheduler unification claim.

## 8. Later-program assignments and nonclaims

Three residuals remain outside W1 and are assigned without being resolved:

- the equal-known-body dual remains typed unresolved-effect accounting;
- the text-only content-fingerprint limitation belongs to the legal-state
  value program; and
- UK diagnostic ordinal fidelity belongs to the UK diagnostic projection
  owner.

The equal-known-body case does not prove distinct producers. The text-only
fingerprint enters the frozen product as the current content root, but it does
not establish full structural or attribute-sensitive legal-state value.
Diagnostic rendering does not change timeline identity, the serving map, or
the bounded ordinal-address decision.

This contract makes no W2 compiled-operation cutover, effective-time,
PIT/materialization, provision identity or lineage, closed legal-state value,
UK map unification, scheduler runtime unification, public schema, persistence,
or retained-artifact-format claim. It neither resolves nor grants W1 authority
over the three later-program assignments.

## 9. Current retained owners and schema disposition

Core retains the pure planner, workspace and one-shot finish, detached-stage
guard-liveness seams, construction-local handles, complete input denominator,
closed producer sum, intrinsic output subjects and keys, construction joins,
transformation algebra, frozen product, independent verifier, and PIT
`TimelineVersionIndexAccount` under the roles stated above. A frontend
retains a P4 coalescence rule only until its lane retires; Finland retains
none.

The frozen product remains an internal in-memory contract. The three
output-account forms retain their version-7 roots and rollback chains. This
cutover changes no public timeline JSON, L2 sidecar, committed event identity,
or other retained artifact format.
