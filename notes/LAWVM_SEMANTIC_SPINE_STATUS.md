> **Status (2026-08-28):** Current. Kind: Descriptive implementation map.
> Authority: repository state only; it does not override normative contracts.
> Owner: LawVM semantic architecture. Review evidence is proposition-local:
> `ae71dba57` is independently **CLEAR** only for the bounded direct-family
> correction; `5d27806b5` / `8213cca6f` remain historical **REWORK** variants.
> The timeline occurrence/history account below describes the checked-out
> implementation and executable pins; it has no independent **CLEAR**
> disposition, and owner ratification of the 41-subject migration remains
> pending.
> Successor: none.

# LawVM semantic-spine implementation status

This document records what the checked-out production tree implements relative
to [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md). It is deliberately
separate from the normative target so that file presence, an observation-only
owner, or a passing local model cannot be mistaken for a serving cutover.

The implementation map describes the checked-out production tree. Named
reviews establish only the propositions they expressly cover; later
implementation and executable regressions do not inherit a **CLEAR**
disposition. Internal plans, reports, and design notes remain evidence only.

## 0. Review posture

The bounded exact-prestate correction reviewed at `ae71dba57` is
independently **CLEAR** for the Finland direct-family profile. It closes the
reviewed source/admission/revision joins and pre-write E2 boundaries; the two
earlier variants remain historical **REWORK** evidence. This document makes
no general-family closure claim and does not extend that **CLEAR** disposition
to the timeline occurrence/history changes described below. Those changes are
implemented and regression-pinned but await independent review and owner
ratification. The incumbent timeline/history and PIT path remains the serving
boundary until a separate reviewed cutover establishes otherwise.

## 1. Status vocabulary

| Status | Meaning |
| --- | --- |
| `SERVING` | The production consumer uses this owner for the stated proposition. |
| `DIRECT_FAMILY` | One bounded production family uses the owner, without a general cutover claim. |
| `OBSERVATION` | The type/account/check exists but cannot decide serving behavior or mutation. |
| `TRANSITIONAL` | A serving or retained owner exists but still combines propositions or retains predecessor semantics. |
| `PREDECESSOR` | The code performs semantics that the target assigns to a different owner. |
| `MISSING` | No implementation owns the target proposition. |

`SERVING` does not mean complete, independently checked, public, persistent, or
qualified for another family. `OBSERVATION` does not mean replay-authorized.

## 2. Serving boundary

The production history and query path remains:

```text
compile_timelines_ex
  -> ProvisionTimeline map + timeline result/accounts
  -> materialize_pit_ex
```

There is no production cutover to a state-history-primary model, public stable
provision identity, explicit legal negative space, closed materialization
request/subject/cut/result algebra, proposition-computation/check/seal
lifecycle, qualified dependency closure or incremental reconstruction,
candidate-neutral compiler-source requirements, a checkpointed complete
candidate universe, an immutable selected set with exact no-fallback reads,
or a checked whole-work compiled program. The U.S. frontend has a typed
underlying-Act/codification evidence ledger, but no qualified separation of
non-positive-law source state from Code-expression projection.

## 3. Owner matrix

| Owner | Current status | Current production fact | Gap to the maintained contract |
| --- | --- | --- | --- |
| Compiler-source requirements/selection/read | `TRANSITIONAL` + `PREDECESSOR` + `MISSING` | `lawvm.substrate.source` owns a four-object source spine and mixed `SourceRole`; `lawvm.substrate.source_history` owns append-only account, policy, selection, availability, and currentness; `lawvm.substrate.source_use` starts from candidate-specific declarations and carries duplicated assessments into plan-bound occurrences/accounts; Finland acquisition receives raw bytes after source choice, applies corrections/parsing, and reconstructs source-use projections post hoc. | No candidate-neutral requirement set, checkpointed complete candidate universe, total candidate/requirement/group account, universe/selection/read-binding/compiler-input checker cuts, immutable compiler-source set, exact selected-read value/account, nominal compiler input, or no-fallback maintained consumer exists. `SourceSelectionResult` and policy still mix selection, byte availability, comparison, and currentness. The reader/consumer is not structurally prevented from seeing acquisition context. Parser/replay/oracle success and selected-read failure must remain unable to select or substitute a source; physical failover is limited to the same exact selected revision and digest. |
| Source-compilation plan/unit/program | `DIRECT_FAMILY` + `TRANSITIONAL` + `PREDECESSOR` | Finland's physical-formula/member-effect population owns intrinsic members and closed Replace values/terminals for one selected family. `FiSourceCompilationProduct` binds production-ordered per-amendment `StageResult[list[ResolvedOp]]` records. `ReplayPlan`, `replay_xml`, and `process_muutoslaki` jointly perform the broader source-order compile/apply/product flow. | No complete selected source-input plan, nominal source-unit computation/account/check, whole-work program outcome/account/check, or direct maintained `HistoryPlan` consumer exists. Live `state`/`base_ir` still enter frontend normalization; program facts remain split across `PhaseResult`/`ReplayProducts`; the selected direct transition is interleaved with compatibility compilation. |
| Base origin and initial history | `PREDECESSOR` | `StatuteContext` parses and normalizes selected base XML into `base_ir`; `ReplayPlan` wraps it directly as `initial_state`; the compatibility fold may replace thin XML from a PDF spine, attach supplements, and insert later-amendment chapter bodies before ordinary replay. `TimelineBaseSeedAccount` enumerates the resulting base projection. | No exact base-source-set/compartment account, total source-to-legal crosswalk, enactment-genesis or imported-snapshot computation, checked base origin, or planner-owned base-history algebra exists. Source gaps can still be bridged by later amendment content in the compatibility state, and optional/base-less materialization remains. |
| Compiled operation occurrence | `TRANSITIONAL` | Core `CanonicalIntent` and Finland member-effect carriers own substantial typed action/payload facts. A request-driven Finland whole-section Replace pilot has a direct typed member/transition consumer, while the ordinary maintained path still uses compatibility `ResolvedOp`/`lo_ops`. Other families retain compatibility carriers. | No single source-member-to-compiled-occurrence-or-terminal owner covers the full compiler population. The pilot is not a default maintained family or history cutover. Source target claim, occurrence identity, plan handoff, and total member terminals are not one canonical rail. |
| Effective-time plan | `OBSERVATION` + `PREDECESSOR` | `core.timeline_plan` declares itself an observation. `compile_timelines` builds and consumes private `_TimelineExecutionSelection` rows while owning live temporal selection, dependency, withholding, target-version producer checks, seeded-workspace reads, and execution order; it separately reconstructs the diagnostic plan and exposes optional `include_plan`/`plan_out` projection. The observer now accounts over the complete declared operation/event inputs separately from execution-authority filtering, retains excluded rows and selector diagnostics, and permits exact-event authority inheritance only from one uniquely selected typed operation. | No checked whole-work-program input, exact actual/scenario history domain, knowledge checkpoint, complete member/relation/wave/group/contribution population, nominal computation, or independent semantic check serves. One pure complete plan must replace the embedded owner and directly feed the unchanged fold; the observer is then a one-way projection and retires at consumer zero. Detailed target: `LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md`. |
| Exact-prestate binding | `DIRECT_FAMILY` + `TRANSITIONAL` | Finland exact whole-section Replace captures immutable prestates and enumerates every section occurrence in its closed direct-family whole-body envelope before applying the exact target predicate. Nonmatching rows, equal-content duplicate rows, and unlabeled occurrences (typed rejected: the non-empty closed target label can never match) remain typed and rooted; snapshot-local structural coordinates keep duplicates distinct; no-eligible, withheld-ambiguous, exactly-one, and unavailable are separate terminals. The production binder invokes an independent checker that reconstructs the denominator from the ephemeral immutable snapshot without retaining that tree in the binding account. Each direct transaction supplies and joins its freshly captured snapshot, so a retained earlier binding cannot authorize the write. | The envelope truthfully records direct source-order origin and effective-time plan membership as not computed; it is not yet a checked plan-bound envelope. Wrong-kind and outside-envelope occurrences are explicit nonclaims of this section-only whole-body profile. Detailed target: `LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md`. |
| Process-local admission | `DIRECT_FAMILY` + `TRANSITIONAL` | For each direct-family member, Finland evaluates admission from the freshly checked binding inside the same private stack frame immediately before the sole witnessed write. The positive decision is not retained or accepted by a mutation API. A post-transaction account keeps only recomputable, explicitly nonauthorizing evidence of the evaluated subject, proofs, and terminal. The former dry-run successor and second semantic executor are deleted. | The gate still belongs to the request-driven, source-order direct profile rather than a checked effective-time plan row. Its evidence account is not a portable permit, and the final six-way transition terminal algebra is not yet the outer owner. |
| Structural transition | `DIRECT_FAMILY` + `TRANSITIONAL` | A request-driven Finland whole-section Replace profile runs one private transaction per member: fresh snapshot and denominator check, exact selected-node join, stack-local admission, exactly one `replace_at_witnessed`, then receipt, observed-write, mutation-boundary, and exact-node checks. An unchanged result is never benign no-write by unchanged roots alone: the detached checker must additionally establish the idempotence proposition from primitives — the checked prestate subject already equals the closed payload and the same witnessed receipt/audit claim no mutation. Before projection, both positive seals recompute from the actual trees the observed changed-path population (equal to the recomputed before/after diff), the landed-primary path (the witnessed first-diff-or-bound-target rule), and every per-path pre/post hash; and they join the remaining carrier facts to closed inputs and the fixed primitive shape: receipt and audit operation identity, the sealing helper constant, the Replace action with every non-replaced footprint category empty, the exact bound target, a clean audit with no matched or receipt-named rule ids, no divergence kind, no source anchor, and receipt/audit footprint agreement. Applied state alone advances the next member. A rejected or failed write retains the committed prestate; an actual checked candidate root is separate evidence and E2 records residuals as non-indexed. The direct consumer rejects residual populations and guards covered targets against reconstructed `ResolvedOp` leakage before installing the folded IR. | The ordinary maintained path does not enter this profile without `source_formula_occurrence_request` and still builds timelines from `lo_ops`; no checked-transition-to-history ingress serves. The outer transition terminals remain the transitional producer vocabulary rather than the settled Applied/BenignNoWrite/Rejected/Withheld/Unavailable/Contradicted algebra. The detached transition checker validates carried facts and roots but does not yet independently reconstruct the complete transition proposition, actual diff, rollback, and history disposition. Identity and negative-space consequences are not atomic with the structural result. No general-family claim follows. |
| Closed legal-state value | `MISSING` with one `OBSERVATION` component | `IRNode`/`IRStatute` are immutable generic IR snapshots; `canonical_state_head` roots their full JSON shape. UK normative-table geometry has a typed non-authorizing observation, bounded independent checker, and timeline probe. | There is no profile-bound whole-work `LegalStateValue`, finite compartment/locus closure, positive-negative occupancy partition, qualified history head, or complete closure outcome/account/check. `IRNode.attrs` and `IRStatute.metadata` remain open mixed-plane bags, and serving UK replay still has a separate table-geometry helper. |
| Legal topology and address space | `PREDECESSOR` + `MISSING` | `IRNode.children`, `IRStatute.body/supplements`, `LegalAddress` root/path/ordinals, timeline address indexes, and substantial materialization ambiguity machinery preserve useful serving structure. Finland product assembly still calls `project_materialized_provisions_wrapper`, `_split_operatives_from_attachments_wrapper`, and wider fold/hcontainer reconciliation after PIT; Core materialization may synthesize active-ancestor carriers and promote legacy rootless supplement addresses. | No exact source-topology computation, total source-to-legal relation, checked ordered legal locus forest, action-specific topology consequence product, or one-way publication-topology owner serves. Source wrappers, legal compartments/parents, current address projection, occupancy, identity, query assembly carriers, and publication wrappers still overlap. Detailed target: `LAWVM_LEGAL_TOPOLOGY_PROGRAM.md`. |
| Provision identity and lineage | `OBSERVATION` + `PREDECESSOR` | `core.provision_identity` has observation carriers; `IdentityLedger` freezes migration events and truthfully emits identity-not-computed results. The Finland exact whole-node Replace path supplies the first real structural transition consumer but carries no identity consequence. | There is no relation-first `EstablishedProvisionIdentity | ImportedIncarnationIdentity | ProvisionIdentityUnresolved` owner, exact-locus imported bootstrap, nominal imported assignment/base-version occurrence, same-slot continuity consequence, complete source-assignment/destination-occupancy binding, or closed scoped `LegalIdentityStateValue`/history. Incarnation and assignment carriers still combine identity with lifecycle/interval facts; version identity includes authority support. `IdentityLedger` is an address-migration observation ledger, while timeless address-cycle checks and timeline rekey/rebirth logic still reconstruct lineage at query/history time. |
| Legal absence | `PREDECESSOR` | Timeline versions can carry `content=None`; compilation emits `TimelineAbsenceAdmissionContext`; PIT validates selected absence against operation/source/compile bindings. | The target is the address-locus-first programme in `LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md`, but no qualified producer/history/consumer cutover exists. Permanent repeal is not yet a state-owned negative region. Query-time admission and tombstone/content sentinels remain predecessors; `ExplicitlyAbsent` and `NoStateAtQuery` are not yet backed uniformly by checked negative state. |
| U.S. legal-expression/codification relation | `OBSERVATION` + `PREDECESSOR` | `us_federal.codification_ledger` carries typed originating-work, underlying-Act replay-account, relation-ledger, checkpoint, and comparison evidence; `nonpositive.resolve_nonpositive_target` supplies parenthetical/href/Table III/note witnesses; the dry-run exposes the source join. The serving compatibility route can use classification evidence to land a Public Law amendment on a USC address. | No exact source-law/Code-expression subject split, complete candidate universe, proposition-nominal relation outcome/account/check, active relation history, underlying-Act legal-state consumer, or Code-expression projection cutover exists. Direct editorial classification-to-USC mutation remains a predecessor. `unmapped` is not proved uncodified status, and fixed-false/projection-only reports are not authority. Detailed U.S.-local target: `jurisdictions/us/spec/US_NONPOSITIVE_TITLES.md` §8. |
| Timeline output occurrence/freeze | `TRANSITIONAL` + `SERVING` | `TimelineMapWorkspace`, produced-version rows, reconciliation receipts, `TimelineVersionIndexFinalization`, and the complete-version-index account co-produce the serving map and accounts. The five-partition producer denominator (`TimelineDeclaredProducerPopulation`, with structurally present but exactly empty migration and committed-contribution arms) is declared immutably before the first write; every write path requires declared membership, and every writable declared producer holds a predeclared zero-output production join. Operation producers reuse one population-wide canonical effect/occurrence projection. Core resolves proposed derivations as an acyclic dependency graph; the identity rider commits only the declared relation kind and the final admitted parent producer-occurrence root, never proposal evidence or failed-proposal status. The production builder freezes each population row's producer projection and root; the row recomputes it through a definition-time captured canonical builder rather than the rebindable production global, and admission consumes the stored root verbatim. Temporal-event producers exclude legacy `event_id`; final-version identity excludes `operation_sequence`, replay-origin `op_id`, and source presentation/apply-diagnostic fields while committing the closed source occurrence. Rows, production/enrichment joins, and reconciliation receipts retain canonical intrinsic-root order. The eight-way role/type validator captures its exact classes and inner helper in one definition-time closure; output-key and produced-row consumers in turn capture that outer validator at definition time. The workspace is runtime-sealed, and direct landings precompute every fallible fact before mutation and then commit without overridable dispatch. A base seed may retain only the exact ordinal-bearing `LegalAddress` emitted by the canonical base walk, installed as its serving-map key, and rejoined during finalization. That bounded location key preserves real flattened siblings whose content coincides but whose omitted parent context differs; it is explicitly not a claim that traversal position is intrinsic provision identity. Private integer handles remain construction-time coordinates with no root or retained field. | Finland emission surfaces answer the intrinsic predicate: the two suffix-migration stages bind different admitted causal-parent relations, while an exact repeat binds the same relation and collides. Duplicate operation-group expiries coalesce only under a unique canonical representative; their accounts and unresolved residuals are closed to the duplicate operation-group-expiry universe. Equal maximal compatibility keys retain every emission and produce a typed blocking unresolved decision whose equal-value tie result is invariant under reversal. The 41 adjudicated recognizer-duplication history pairs (7 original plus 34 formerly blocking pairs across 20 parents) are migrated process-locally under a content-hash-pinned exact-subject manifest. Executable tests independently literal-pin the manifest root as well as the 27/10/4 census, every current migrated materialized digest, and the complete migrated timeline-history digest of every affected parent. The earlier all-row byte-parity comparisons remain measurements, not committed counterfactual proofs. The full corpus sweep was collision-free, but owner ratification remains pending at the freeze step. Unmanifested pairs remain typed blocking collisions; no positional fallback is admitted. The standalone-event atomic write plan, an enforced exclusive writer across every serving mutation route, post-construction frozen-root mutation resistance, account integration of the declared population, and a checker independent of the mutable workspace remain later contracts. |
| PIT selection and composition | `SERVING` + `PREDECESSOR` | `materialize_pit_ex` returns `MaterializationResult`, `IRStatute`, degradation metadata, tombstones, coverage, and substantial lineage/materialization evidence. The final Finland caller supplies lineage-adjusted timeline mappings plus loose base/query/callback/admission inputs rather than a subject built from the final `TimelineCompilationResult`. | There is no closed `MaterializationRequest`/`MaterializationSubject`, exact base-root-plus-timeline locus denominator, complete final-index candidate population, `SelectedLegalStateCut`, overlap-partitioned snapshot-relation set, closed legal-state value, or completed/withheld/unavailable result algebra. Selection remains interleaved with content cleaning, sparse-ownership inference, migration/rekey choice, query-time absence admission, topology heuristics, and publication projection. |
| Computation lifecycle/check/seal/retention/reuse | `TRANSITIONAL` + `PREDECESSOR` | `StageResult`, `PhaseResult`, transition/certificate accounts, public certificate schema, promotion-chain carriers, and a bounded assurance composition pilot exist. Artifact-store and reuse-admission scaffolds are implemented in Core and exercised by tests. | There is no landed common claim/producer/computation-reference lifecycle with proposition-nominal outcomes, accounts, checks, and checked wrappers. `StageResult` remains a broad generic compatibility carrier; `PhaseResult.merge` retains later-output-wins plus accumulated semantic side streams. Current artifact identity combines semantic and retention concerns, storage IO lives in Core, and no non-test source consumer of the store/reuse scaffold was found at the review base. A universal dossier is not the target. |
| Dependency closure/freshness/incremental reconstruction | `OBSERVATION` + `PREDECESSOR` | `StageDependencySchema` rejects missing, unknown, or duplicate declared string roles; `StageReuseAdmission` compares stored-artifact dependency roots with supplied live-head roots. Finland cited scope has one detached five-role schema used by tests/qualification surfaces. | Declared role-map completeness is not a qualified dependency theorem. There is no production owner for a complete current closure account, freshness obligations, exact checked reuse decisions, current/prior unit correspondence, removed-unit accounting, or fresh aggregate reconstruction. The store-coupled scaffold and live-head equality cannot claim semantic reuse; no serving or persistent cutover follows. |

### 3.1 Finland compiler-source-selection predecessor boundary

The maintained target is
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).
Current production supplies useful source identity, account, designation,
availability, correction, and review facts, but it does not close the selection
proposition:

- `SourceRole` combines source legal function with compiler, comparison,
  display, and evidence uses;
- `SourceUseDeclaration` starts from a named candidate rather than a
  candidate-neutral compiler requirement;
- `SourceUseAssessment` facts are duplicated into plan-bound occurrences and
  `SourceUsePlanAccount` rather than joining one total candidate account;
- `SourceSelectionResult` and `SourceHistoryPolicy.require_available_bytes`
  combine selection, current read availability, comparison status, and
  currentness;
- Finland corpus/archive lookup and `ReplayPlan.amendment_records` choose
  amendment inputs before `ProcessAcquisitionContext.acquire` reconstructs
  source-use evidence around the already chosen bytes; and
- `ProcessAcquisitionContext` receives raw `xml_bytes` and may apply
  corrections/parsing without a nominal selected-read/compiler-input binding;
  and
- no exact selected-source reader limits provider failover to replicas of the
  same selected revision or prevents fallback/reselection after the revision
  is unavailable or fails to parse.

The first safe vertical is Finland-local: define an amendment-instruction
requirement for `2026/87 -> 2023/127`, replicate it on `2026/100 -> 2024/716`,
observe the exact pinned checkpoint/universe, shadow pure selection without
I/O, then bind one immutable exact read and nominal compiler input to the real
amendment source-unit compiler. Universe, selection, read-binding, and
compiler-input checks remain distinct. Selected-read/parser failure cannot
reselect; only an exact physical replica of the same revision/digest may
fail over. The selected-family semantic alternate-revision chooser, fallback,
reread, and post-hoc source-fitness owner are deleted in that cutover. This
does not delete within-selected-artifact syntax selection or same-revision
physical replica failover. This does not change serving
timelines or PIT, and Core promotion waits for a materially different second
frontend.

### 3.2 Finland source-compilation predecessor boundary

The maintained target is
[LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md).
Current production provides several useful ingredients without closing that
proposition:

- `ReplayPlan` combines source/replay selection with `StatuteContext`,
  `initial_state`, mutable-shaped amendment records, oracle context, and
  expression projections;
- `replay_xml` remains the broad compatibility orchestrator from source
  acquisition through source-order fold, timeline/PIT assembly, evidence, and
  terminal projections;
- `ProcessFrontendNormalizationContext` supplies live `state` and `base_ir` to
  source normalization/compilation, with no complete owner-disposition census;
- the whole-section Replace member-effect population is a total direct-family
  source/member carrier, but not a nominal source-unit computation/check;
- `FiSourceCompilationProduct` binds ordered compatibility stages rather than
  a complete selected source-input population, plan, or program crosswalk; and
- temporal, migration, source-effect, relation, and lifecycle facts remain
  loose compatibility streams rather than one checked program value/account.

No type or file named like source compilation changes serving ownership. A
cutover requires a real selected-family consumer plus predecessor deletion;
the incumbent timeline/history compiler and PIT materializer remain serving.

### 3.3 Finland base-origin predecessor boundary

The maintained target is
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md). Current
production supplies useful inputs but no checked base origin:

- `StatuteContext` combines metadata/body bytes, normalized `base_ir`, source
  observations and normalization facts, issue date, work binding, open ingest
  metadata, attachments, and physical occurrences;
- missing source metadata can become success-shaped `0/0`, `Unknown`, or empty
  values inside that context;
- `prepare_replay_plan` applies source corrections, expression pairing,
  work-id binding, optional PDF-spine substitution, and attachment projection,
  then constructs `ReplayState(ir=ctx.base_ir)` directly;
- `seed_missing_chapters` scans later amendment sources and inserts chapter
  payloads before the amendment fold. Its findings preserve useful evidence,
  but the inserted content is not proved original genesis;
- `TimelineBaseSeedAccount` accounts the supplied base projection and permits
  compatibility seed dates such as `0000-00-00`; and
- `materialize_pit_ex` still accepts an optional base and retains the
  `unknown/unknown` diagnostic compatibility path.

These paths remain serving predecessors. The first safe work is an
observation-only exact Finland base-source-set/account with a finite role and
compartment denominator, followed by a total source-to-legal elaboration and
shadow qualified genesis programme. Separate source-set, elaboration,
legal-state, mode, and compatibility-projection checks must remain independent
of chapter seeding, replay, timeline, PIT, and oracle code. A direct whole-work
consumer must bind the checked base origin and delete the selected-family peer
`StatuteContext` semantic owner in the same wave. `1990/1295` is the required
negative source-frontier witness: its later chapter material may become only a
typed observation, later transition, or later-horizon snapshot candidate; it
cannot be retrojected into the original base state. This remains design and
observation work only, with no serving cutover.

### 3.4 Dependency/reuse scaffold boundary

The current dependency and reuse classes preserve useful fail-closed mechanics:
canonical role ordering, missing/unknown-role rejection, exact root comparison,
and corrupt-artifact rejection. Their present scope is narrower than the
maintained [dependency-closure contract](LAWVM_DEPENDENCY_CLOSURE.md):

- `StageDependencySchema` closes only the roles declared by its caller; it has
  not been qualified against every load-bearing input of a production stage;
- `StageDependencyDimension(role: str)` does not supply stage-nominal
  dependency meaning or complete-population obligations;
- `StageReuseAdmission` couples reuse to `StageArtifactIdentity` and treats
  supplied upstream-head equality as freshness rather than running named
  current freshness queries;
- `StageArtifactIdentity` mixes semantic, producer, evidence, policy/profile,
  and retention concerns; and
- `StageArtifactStore` contains filesystem, locking, JSON/base64, and atomic
  publication mechanics in Core without a known non-test source consumer.

`finland.cited_scope_stage` is a detached reference/qualification adapter. Its
five declared roles demonstrate role-map accounting but do not establish a
qualified semantic dependency closure, persistent consumer, checked reuse
owner, or current-population incremental compiler.

### 3.5 Closed legal-state predecessor boundary

The maintained target is
[LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md).
Current production has useful immutable tree and hash mechanics but does not
close that proposition:

- `IRNode.attrs` and `IRStatute.metadata` accept open JSON-shaped fields from
  legal, source, evidence, operation, workspace, and publication planes;
- `canonical_state_head` commits a full generic `IRNode`/`IRStatute` JSON
  snapshot, while `StateHeadCache` uses process-local object identity only as
  an operational memo;
- transition, operation-group, apply-seam, UK replay, and assurance consumers
  already depend on that legacy root, so it cannot be redefined in place;
- no value profile owns a finite compartment population, legal component
  product, locus universe, active positive/negative partition, or explicit
  identity-outside-profile variant; and
- no `QualifiedLegalStateHead` separates value equality from predecessor,
  instant, branch/scenario, and state-divergent authority/applicability.

One bounded UK component is further advanced. The
`normative_table_geometry` module types the existing fine-scale table family,
explicit spans, coordinate ownership, empty slots, header associations, and a
domain-separated root. `normative_table_geometry_checker` independently
expands bounded rectangles and recomputes the root, and the timeline probe
emits non-authorizing before/after observations. The objects forbid replay
authority. The serving `replay_table_geometry` helper remains a peer semantic
reader, so the family is observation-only rather than a direct state-value or
replay cutover. The adapter still reads raw IR attrs/text, and its checker does
not establish source normalization, complete legal candidates, header legal
authority, profile/value-domain binding, component-account totality, or exact
serving-consumer correspondence.

The next bounded work is a current consumer census, complete-family
qualification, exact serving comparison, one direct checked-geometry
consumer, and same-wave deletion of that consumer's duplicate attr/geometry
interpretation. The census includes `column_index` and selector/relation-scope
semantics as well as spans and coordinate ownership. Only then may the
geometry become a component of an address-closed state profile. This grants no complete UK state,
materialization, public schema, persistence, generic table algebra, or Finland
PDF-layout claim.

## 4. Current effective-time predecessor

The serving planner is embedded inside `core.timeline.compile_timelines`.
Before its first timeline write it constructs `_TimelineExecutionSelection`
from the temporal selection account, accepted/withheld/excluded operation
references, executable event references, and incumbent ordering decisions. The
mutation fold consumes that private carrier.

The same function separately reconstructs a `TimelineCompilationPlan` in
`_build_prewrite_compilation_plan`. `core.timeline_plan` truthfully describes
that value as observation-only. `compile_timelines_ex(include_plan=True)`
exposes it through the `plan_out` sink; observer absence or failure is not
supposed to control ordinary execution.

At review base, temporal selection has separate complete-input and executable
accounts. The plan projection retains authority-excluded operation rows,
standalone events, duplicate-selector and identity diagnostics, while replay
still consumes only the authority-filtered account. An exact event selector
may inherit authority only when it identifies one typed operation by source
statute and operation id. Unmatched, ambiguous, and sourceless events remain
unbound and excluded. An empty incumbent operation id is retained only with
the explicit identity-unavailable residual; it cannot masquerade as an
ordinary join key.

This is not yet the effective-time owner specified by
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md):

- loose operation/event inputs and compatibility base state replace a checked
  whole-work program and checked base origin;
- no exact actual/scenario history-domain or knowledge-checkpoint subject is
  closed;
- member, relation, wave, group, contribution, and withholding populations do
  not share one nominal computation/account;
- touched-address, new-insert, target-version-producer, and base occupancy
  decisions still consult the seeded `TimelineMapWorkspace` or equivalent
  embedded facts;
- planning envelopes and later exact candidate populations are not separated
  across the general serving route; and
- the observer reconstructs producer facts rather than independently checking
  the semantic plan.

The first bounded cutover is the actual-enacted fixed-date incumbent program:
extract one nominal private plan in place, make the unchanged fold consume it,
delete `_TimelineExecutionSelection` and duplicate partition/order ownership,
then derive the diagnostic observer one way. It grants no target-binding,
timeline-output, PIT, lineage, contribution, scenario, public-schema, or
state-history-primary change.

## 5. Current direct-family transition

The deepest cutover is the Finland exact whole-section Replace path:

```text
FinlandAmendmentMemberEffectPopulation
  -> FinlandExactPrestateBinding
  -> FinlandReplaceAttemptPopulation
  -> FinlandStructuralReplaceTransitionPopulation
  -> FinlandStructuralReplaceConsumerAccount
```

The production builder calls the transition population “sealed” and checks it
before the direct consumer folds eligible outcomes. The binder closes and
independently reconstructs the direct-family whole-body section denominator
from an ephemeral immutable prestate. Each member transaction freshly joins
that snapshot, evaluates its positive gate only in the write stack frame, and
calls `replace_at_witnessed` exactly once. The former dry-run successor and
second semantic executor are deleted. Failed or rejected transactions return
the exact committed prestate, keep only actual candidate-state commitments as
separate evidence, and cannot advance the next member or E2 index.

This is meaningful direct-family transaction ownership, but “sealed” remains
stronger than the full target proof cut. The envelope still records
effective-time plan membership as not computed. The settled six-way outer
terminal algebra, independently reconstructed complete transition proposition,
intrinsic lineage, closed legal state, atomic negative consequences, and total
history-ingress disposition remain unproved.

This route is still a request-driven pilot. `process_pipeline` enters it only
when `source_formula_occurrence_request` is supplied; the ordinary maintained
path remains compatibility `ResolvedOp` execution. The pilot may update its
local folded IR, but `ReplayProducts` still constructs `ProvisionTimeline`
from `lo_ops`. A maintained family cutover therefore also requires one typed
checked-transition/history-input join, ordinary-path consumer migration, and
same-wave deletion of the selected-family compatibility mutation/history
dispatch. A pilot no-leak guard is not that deletion.

The next transaction-specific proof cut is therefore not another executor or
admission carrier. It is a proposition-nominal transition computation plus an
independent checker that reconstructs the complete candidate population,
actual diff, receipts, rollback, terminal, and history-ingress disposition.

Relevant implementation centers:

- `src/lawvm/finland/exact_prestate_binding.py`
- `src/lawvm/finland/phase_local_admission.py`
- `src/lawvm/finland/structural_replace_transition.py`
- `src/lawvm/finland/structural_replace_transition_check.py`
- `src/lawvm/finland/structural_replace_transition_consumer.py`
- `src/lawvm/finland/structural_replace_transition_consumer_check.py`
- `src/lawvm/finland/process_pipeline.py`

## 6. Current timeline owner

The serving timeline compiler constructs a private `TimelineMapWorkspace`,
finishes it once, and finalizes the map with produced-version, reconciliation,
legacy-index, and complete-index values. This is stronger than a bare map plus
post-hoc report and must be preserved through replacement.

The producer denominator is now fixed before writes: the workspace accepts a
one-shot `TimelineDeclaredProducerPopulation` covering all five partitions
(base, operation, temporal event, and the structurally present but exactly
empty migration and committed-contribution arms), refuses any produced-version
write whose producer is not a declared member, and predeclares a zero-output
production join for every writable declared producer.

The output-identity projection now separates closed value and occurrence facts
from compatibility and account evidence. A final version commits content, its
effective/enacted/expiry interval, variant and applicability status, snapshot
ownership, the replay origin's semantic action/address/effective facts, and a
closed source occurrence: source unit, exact anchor, effective moment,
authority/status layer, branch, and scenario. Source raw text, title,
correction/commencement presentation, source expiry explanation, and expected
apply count remain in the full carrier/account projection and do not remint the
version occurrence. `ProvisionVersion.operation_sequence` and
`ProvisionWriteOrigin.op_id` likewise enumerate an incumbent compile and are
excluded. The serving map still stores the exact `ProvisionVersion` objects,
including every excluded evidence and compatibility field.

Operation producer roots are derived once for the complete declared operation
population by the canonical effect/occurrence owner. Each population row
carries the production builder's frozen producer projection and root, then
recomputes both through a definition-time captured canonical builder that does
not resolve the production builder global. Production admission consumes the
stored root verbatim. Rebinding the builder or a later projector therefore
cannot make construction and checking agree on a widened preimage. Changing
only `op_id` or sequence cannot create another producer. The production
boundary and plan both consume that same population identity, including for a
blank legacy `op_id`.
If the canonical owner is unresolved, both carry the same typed identity status
and residuals; if two inputs remain indistinguishable, production refuses the
repeated producer root and the plan records the same collision class.
Temporal-event roots commit kind and temporal bounds, binding/group facts,
activation rule, exact selector and scope, derived-intent witness, and source
facts, but not enumerated `event_id`.

Real Finland qualification demonstrated the consequence. Generated
suffix-migration stages propose `OperationOccurrenceDerivation`; Core resolves
the closed candidate graph in dependency order and rejects cycles. A proved
child commits only the fixed parent-relation kind and the admitted parent
producer-occurrence root. Proposal rule ids, coordinates, and other proof
evidence remain in the proof account and cannot mint identity. If the parent is
itself proved-derived, the child binds that parent's final ridered root; if the
parent derivation is unresolved, the child carries a typed unresolved residual.
An anchorless parent remains a partial occurrence with its missing-anchor
residual, but its admitted producer root can still prove the causal relation.
Failed or ambiguous proof retains its typed residual in the identity/evidence
account, but that proposal-derived status is excluded from the producer
preimage. Its producer root is exactly the unridered root for the same
operation. The only producer residual codes retained are redundant intrinsic
missing-effect-id, source-unit, effective-moment, and exact-anchor statuses,
each recomputed from facts already committed in that preimage.
The two `1993/1709` Finland suffix stages bind different parent relations and
remain distinct; an exact repeated stage binds the same relation and collides.

Duplicate operation-group expiry emissions are coalesced at the emission
surface by `TemporaryEventCoalescenceResult`, which validates the exact input
object population against retained plus coalesced emissions and requires its
accounts and representative residuals to exactly partition only duplicate
operation-group expiry facts. Commencement and other binding domains cannot be
labeled coalesced. The declared canonical-max compatibility-witness policy may
coalesce only when the maximal key is unique. Equal maximal keys do not select
by position: every input stays retained and a typed blocking representative
residual records the unresolved compatibility decision. For intrinsically
equal emission objects, reversing their input order yields an equal validated
result carrier.
`normalize_and_compile_ops` can retain the typed result through its explicit
coalescence-result sink; projecting findings does not erase the account when
that evidence product is requested.

The exact history manifest admits 41 recognizer-duplication pairs across three
named families: 7 original pairs plus 34 formerly blocking pairs across 20
parents admitted process-locally. Each six-part subject names the retained and
coalesced recognizers; the closed manifest is content-hash-pinned and its
validators recompute against captured populations, never a rebindable module
alias or shape wildcard. Typed accounts conserve every row. Executable tests
independently literal-pin the manifest root, the 27/10/4 census, all 41 current
migrated materialized digests, and the complete migrated timeline-history
digest of every affected parent. The
earlier per-pair all-row/materialized byte comparisons and full-corpus sweep
remain qualification measurements, not executable counterfactual proofs. The
sweep observed zero producer-identity or output-key collisions; owner
ratification remains pending at the freeze step. A pair outside the exact
manifest remains a typed blocking collision.

Base-seed roots take the bounded alternative permitted by the identity ruling:
they commit the exact `LegalAddress` emitted by the canonical base walk only
because that address is installed as the serving-map key and rejoined against
the map during finalization. This preserves a real UK shape in which flattened
kind, label, words, and content root coincide while different enclosing
definition terms are no longer present in the flattened address. The sparse
ordinal is an admitted serving location coordinate, not intrinsic provision
identity, and no population ordinal or unrelated traversal counter is admitted.

Produced rows and their `population_coordinate`, production/enrichment joins,
and reconciliation receipts retain canonical intrinsic-root order. The closed
eight-way role-to-exact-type admission contract captures both the actual class
objects and the validation helper at module construction inside its validator.
Output-key computation and produced-row validation each capture that outer
validator at their own definition boundary; rebinding the constructor, inner
helper, and outer-validator globals cannot alter admission.
`TimelineMapWorkspace` is both statically final
and runtime-sealed. Each direct landing computes every fallible key, slot,
timeline, row, and join before its first mutation, then commits directly with
no overridable dispatch. Private occurrence handles remain construction-time
workspace coordinates with no root, codec, or retained field.

It is still transitional for four concrete reasons:

1. entry/value/producer relations are kept in parallel workspace structures
   and reconciled later; their derived roots are not yet frozen against later
   in-memory mutation;
2. the standalone temporal-event helper still mutates the live serving map
   before the workspace reconstructs those writes, so its atomic write plan is
   not closed;
3. workspace ownership is not yet the enforced exclusive writer contract for
   every serving mutation route;
4. the complete account/check path is coupled to incumbent construction and
   does not independently reconstruct the producer-to-final-map bijection.

Relevant implementation centers:

- `src/lawvm/core/timeline.py`
- `src/lawvm/core/timeline_occurrence.py`
- `src/lawvm/core/timeline_results.py`
- `src/lawvm/core/timeline_invariants.py`
- `src/lawvm/core/ir.py` (`ProvisionTimeline`)

## 7. Current materialization predecessor

The serving `materialize_pit_ex` signature accepts optional base, bare
territory, semantic label-normalization callback, separate expiry horizon,
migration events or lineage plan, query-time absence-admission context, and an
optional version-index account. Those arguments expose exactly the semantic
owners that the target
[materialization contract](LAWVM_MATERIALIZATION_CONTRACT.md) closes upstream
or separates into a different proposition.

The implementation currently:

- selects versions and constructs active address maps in the same serving
  operation;
- accepts a base-less path and retains `unknown/unknown` identity while
  reporting a missing-base issue;
- models selected/inactive/missing-scope/equal-rank states but not a total
  candidate disposition and locus-outcome algebra;
- folds migration/native-rebirth choices and same-wave address behavior during
  query;
- validates selected absence using operation/source/compile bindings at query
  time;
- infers sparse preservation and performs legal/public content cleaning and
  base normalization;
- applies body/supplement/topology promotion and temporary ancestor masking;
  and
- returns an `IRStatute` even for `degraded_missing_scope` or
  `degraded_timeline_issues` rather than withholding the completed legal value.

`MaterializationSelectionProjection`, `MaterializationCoverage`, tombstone and
temporary-expiry accounts, and lineage decisions are valuable predecessor
evidence. They do not yet establish the target request, subject, cut, relation,
assembly, or independent-checker propositions. No observation-only target
materializer or first-family cutover is present at the named review base.

The first safe work is a read-only argument/helper/consumer census and exact
`BasePlusCompleteSubtreeProfile` classifier, followed by observation-only
request/subject/locus/candidate construction from the final
`TimelineCompilationResult`. Total selection and cut comparison come next;
pure assembly waits for an exact checked base legal state. The first semantic
consumer is the selected profile branch inside `materialize_pit_ex`, and the
first production caller is the final Finland replay-product materialization
call. `2026/87 -> 2023/127` sections 3 and 4 and `2026/100 -> 2024/716`
section 1 are qualification candidates, not eligibility rules. No serving
change precedes family qualification and same-wave predecessor deletion.

Relevant implementation centers:

- `src/lawvm/core/timeline.py`
- `src/lawvm/core/timeline_materialization.py`
- `src/lawvm/core/timeline_results.py`
- `src/lawvm/core/timeline_lineage.py`
- `src/lawvm/core/temporary_expiry_presence.py`

## 8. Current identity and absence predecessors

`core.provision_identity` is deliberately non-authorizing, but its current
carrier boundaries are not the target identity algebra:

- entity/source-shaped observation identifiers are synthesized without the
  target established/imported/unresolved relation outcome;
- `ProvisionIncarnationId` carries `terminal_event_id` even though the digest
  excludes it;
- `ProvisionVersionId` includes `authority_regime` in semantic identity;
- `AddressAssignmentId` includes `valid_to` in assignment identity;
- `IdentityLedger.current_address` follows migration events but cannot prove
  entity/incarnation continuity;
- no binder closes the source assignment and complete destination occupancy
  population for a one-to-one reassignment; and
- `MaterializationLineagePlan`, prefix migration waves, native-rebirth
  selection, and structural-renumber metadata remain address-rekey
  predecessors rather than projections from a checked relation.

The first safe executable work is therefore a current-head consumer census,
then an observation-only Finland imported bootstrap for `2023/127` sections 3
and 4 with `2024/716` section 1 as replication, followed by a same-slot
identity-continuity shadow over their existing `2026/87` and `2026/100` exact
Replace transitions. Those statutes are qualification candidates, not
eligibility rules. Atomic selected-Replace cutover requires the legal and
identity successor candidates to share one private transition workspace and
deletes duplicate selected-locus identity scaffolds in the same wave. A real
one-to-one reassignment witness and nearby negative shape must be selected by
the census before reassignment work starts. Serving timeline placement and PIT
materialization remain unchanged.

The current address-cycle rule prevents nontermination in the timeless
`MigrationEvent` chain resolver. It is not evidence that an ordered,
non-overlapping return to a previously held address is an identity-history
cycle; the target uses distinct assignment occurrences and interval/occupancy
checks.

Likewise, permanent repeal is represented through optional timeline content,
tombstone/shell conventions, and a compile-owned absence-admission context.
These are retained serving predecessors, not precedent for the target state,
lineage, or materialization contracts.

The maintained target is
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md):
first census the real repeal/absence/null-content/tombstone/expiry paths, then
qualify one frontend-local exact permanent-repeal address consequence in
observation, produce it atomically with the transition, project it into the
incumbent timeline, and cut materialization over with predecessor deletion.
No real qualifying witness has been selected at this review base. Identity
closure and rebirth semantics remain withheld until exact lineage and
assignment ownership exists; Core promotion waits for a second frontend.

Relevant implementation centers:

- `src/lawvm/core/provision_identity.py`
- `src/lawvm/core/identity_ledger.py`
- `src/lawvm/core/timeline_lineage.py`
- `src/lawvm/core/timeline_materialization.py`
- `src/lawvm/core/timeline_results.py`
- `src/lawvm/estonia/snapshot_identity.py` (non-authorizing observation
  predecessor; it does not qualify the Finland relation-first vertical)

## 9. Current computation-lifecycle predecessors

The implementation census at the review base found widespread live use of
`StageResult`, `CoverageCertificate`, and compatibility authority projections.
Those uses prevent a mass replacement and do not prove that the generic shape
is the exact account algebra for any proposition. Several call sites also use
optional stage values; unavailability has not converged on closed nominal
outcomes.

`PhaseResult` still combines a primary output with findings, temporal events,
migrations, source effects, effect relations, and lifecycle events. Its merge
law makes the later output win and accumulates the side streams. That is a
useful predecessor, not the target relation between two proposition-specific
computations.

`core.stage_artifact_store` currently owns filesystem paths, locking, temporary
files, atomic replacement, JSON/base64 encoding, and a six-plane artifact
shape. Its artifact identity combines implementation, semantic input,
evidence, policy, profile, and dependencies. `core.stage_reuse_admission`
contains valuable exact-root and dependency comparison mechanics, but source
inspection found no non-test production consumer of either scaffold at this
review base. Before adoption, the retained-consumer census must establish a
real lifecycle; otherwise useful tests are banked and the scaffold is moved to
a boundary or deleted. File existence and outer digest agreement never become
a semantic cache hit.

The target disposition is specified by
[LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md). It calls for a
family-by-family vertical cutover with one-way compatibility projections, not a
parallel generic result hierarchy or a cache consumer invented to justify the
abstraction. Its dependency, freshness, invalidation, and current-population
requirements are specified by
[LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md); the current
schema/store/admission classes do not satisfy that target by existing.

## 10. Maintenance rule

Update this document in the same semantic change when any of the following
occurs:

- a production consumer switches to a new spine owner;
- an observation becomes blocking or serving;
- a predecessor semantic route is deleted or retained by explicit decision;
- an identity/root/profile/schema changes;
- the serving timeline or PIT owner changes;
- a common claim/producer/check/seal/retention/reuse lifecycle is adopted;
- a dependency contract, freshness owner, or incremental-reconstruction path
  is qualified or begins serving;
- a source-compilation plan/unit/program owner or consumer is qualified or
  begins serving;
- a base-source-set, base-origin, or planner base-history owner is qualified or
  begins serving;
- an effective-time plan, exact-prestate binder, transaction-local admission,
  or atomic consequence profile is qualified or begins serving;
- a public or persistent contract is introduced.

Every update must bump the review commit, name the exact proposition and
family affected, and distinguish landed production code from unmerged or
observation-only work. A test or file existing is not itself a status change.
