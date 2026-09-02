> **Status (2026-08-30):** Current. Kind: Descriptive implementation map.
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
| Timeline output occurrence/freeze | `TRANSITIONAL` + `SERVING` | `TimelineMapWorkspace`, produced-version rows, reconciliation receipts, `TimelineVersionIndexFinalization`, and the complete-version-index account co-produce the serving map and accounts. The immutable five-partition producer denominator is declared before the first write, every write requires membership, and every writable producer starts with a zero-output join. For each operation row the inspectable producer supplies a candidate, while the row independently rederives the complete intrinsic identity and producer projection from the exact `LegalOperation`, admitted derivation, and retained derivation residuals through definition-time-captured operation-calculus callables; supplied and recomputed values are compared by named canonical-projection/root comparisons. Every step-3 timeline identity root crosses `timeline_identity_hash`, which recursively requires exact JSON scalar, list, dictionary, and string-key species before serializing the unchanged projection with the definition-time-captured substrate canonical serializer and hashing those bytes with a captured SHA-256 constructor. A source guard rejects direct substrate-hash imports or calls on the timeline module surface. On the audited candidate, producer, receipt, join, account, and output-subject surface, every direct scalar field that enters identity bytes is checked against its declared exact field species before comparison or hashing: enums require their exact enum class, integers exclude booleans, booleans require exact booleans, and string or optional-string fields exclude other scalars and string subclasses. Candidate address and source-anchor JSON projections additionally validate their closed key sets and every nested container, string, and integer field. An unresolved effect producer commits its recomputable `EffectIdentityBody` facts. Draft and final-row construction capture output-key computation, and the final row cross-checks producer root, role, subject root, canonical address projection, and final-version root against its own fields; subject and key admission compare their derived roots. The role/type validator separately captures its exact classes and helper. `TimelineVersionIndexFinalization` retains the supplied base occurrence population and exact typed producers, derives every production join's input-occurrence and terminal-receipt roots from its retained producer, and rejoins each join's row identities, row roots, and exact integer count to the produced-version ledger. Each produced ledger row's root commits the intrinsic root of its exact landed initial version. Every retained enrichment join carries exact before/after versions whose roots recompute, forms one creator- and canonical-address-stable chain from that committed initial version to the exact ledger terminal version, names retained creator and temporal-event production joins, and is charged exactly to that temporal-event join. Finalization first requires every map key to equal its `ProvisionTimeline.address` by checked canonical projection bytes, then rejoins the ledger to the serving map by exact canonical address/version-projection multiplicity, so every retained terminal after-version reaches the corresponding serving carrier projection. Expiry coalescence captures the event-fact projector and compares facts by canonical projection at the builder and each account, residual, and result validation boundary. Exact-operation temporary emissions bind compatibility id, event source, exact projected target scope, owned group/date facts, and event shape to the source operation; an operationless row requires a blank compatibility id and contributes no unproved evidence discriminator to representative ordering. The legacy address identity token renders validated primitives without `LegalAddress.__str__`; it remains byte-compatible for committed identities and diagnostics but is non-injective for delimiter-bearing labels, so validation decisions use the checked canonical projection key. The full serving-history version projector captures its applicability, replay-origin, content-hash, and complete source projectors at definition time; the enrichment projector, changed-field derivation, and workspace capture the remaining end-to-end call chain. The mapping descriptor, substrate serializer, and SHA-256 constructor are likewise captured at their stated definition boundaries. The workspace is runtime-sealed, owns one private state instance, refuses copying and reconstruction, and publishes complete detached candidates through one predecessor-checked state replacement. Direct landing, enrichment, standalone-event batches, empty-shell installation, and chronological resealing preflight their complete map/account updates before publication. Finish stages a separate detached candidate, runs every fallible state-consuming stage on disposable detached state, rejoins the exact declared writable population—including every zero-output producer—to the candidate's slots, rows, indexes, and joins, publishes the unexposed candidate through one final state assignment, and permanently closes every writer method. Private integer handles remain construction-only. The accepted standalone-event serving route plans from one immutable `StandaloneEventPlanningRequest` retaining the exact selected-operation or operationless writer subject, exact input population, and immutable current snapshots. A one-shot workspace binding retains the exact ordered event population, complete input account, operation and operation-identity populations, per-event typed `StandaloneEventAuthoritySelectionPopulation`, exact target-statute and authority context, and definition-time-captured planner. The pure planner has exactly five terminal families—write batch, no write, withheld, unavailable, and contradicted—and write batches contain only append or replace variants. The planner, standalone-event subject validator, and temporal-event authority binding are captured at definition time. `TimelineMapWorkspace.apply_standalone_event_plan` is the one serving workspace application boundary for these plans: it performs exact preflight, canonical replanning and comparison, stages a detached candidate and publishes the canonical outcome through one final state assignment. Unsuccessful publication leaves the active predecessor unchanged. The defanged legacy reduced-provenance route is typed, nonmutating, and unavailable. Finish now freezes serving, placement, and output-account primitives under separate value-map, occurrence-mapping, and output-account roots. At this boundary, the returned serving graph reconstructs the `ProvisionVersion` content tree, source/expiry/anchor carriers, applicability predicates, and replay-origin graph; a sealed replay origin also reconstructs its operation and typed riders. Repeated occurrences of one source version reuse only this detached serving graph. The returned population is the value source for the frozen serving primitive, and `TimelineMapWorkspaceFinishBundle.require_frozen_consistency` explicitly reruns product validation and serving-map reprojection equality. Product validation reconstructs final-version commitments and address/coordinate rows from that primitive and joins them to both root preimages. Account populations that are relations are canonicalized, including writer coordinate receipts; timeline chronology and the ordered write/receipt relation retain their sequence. Candidate-selection residuals commit canonical per-candidate state rows, while presentation wording remains root-inert. A separately loaded verifier accepts only the frozen primitive bytes, root inventory, and schema/profile identities; independently reconstructs the producer population, terminals, outputs, transformations, placements, the canonical standalone planning-input relation and its root references, residual conservation, bijections, and all three roots; and returns typed agreement or disagreement without compiler, planner, repair, selection, mutation, or replay-authority capability. Ordinary `compile_timelines_ex` results outside this finish boundary retain the incumbent sharing model. | Finland qualification still establishes only proposition-local evidence: two suffix stages bind distinct causal parents while an exact repeat collides; the 41 adjudicated recognizer-duplication pairs remain process-local under the content-pinned manifest, with literal census and product pins. Unmanifested pairs remain typed blocking collisions. Equal known effect bodies with different unavailable bytes remain an unresolved-effect accounting case and do not prove distinct producers. The independent verifier and replacement-construction battery are landed. Deletion of the defanged predecessor routes and publication of one current contract remain later work. Those later contracts do not change the accepted standalone-event boundary, the value-map or occurrence-mapping pins, or the disclosed version-7 output-account schema. |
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

The accepted standalone-event serving route now plans from one immutable
`StandaloneEventPlanningRequest`. The request retains a writer subject, exact
input population, and immutable current timeline snapshots. The subject binds
the event, target statute, selected authority source, branch context, and
policy; its selected-operation variant also binds the exact operation and
producer occurrence, while its operationless variant names no operation. The
input population retains the exact ordered event population, complete input
account, operation and operation-identity populations, and typed
`StandaloneEventAuthoritySelectionPopulation`. The pure planner receives no
mutable workspace or callback and
returns exactly one of five terminal families: write batch, no write, withheld,
unavailable, or contradicted. A write batch contains only append-version or
replace-version writes.

Serving construction captures the planner and temporal-event authority binding
at definition time; the planner captures its standalone-event subject validator
at definition time. One one-shot workspace binding retains those values with
the exact planning population. `TimelineMapWorkspace.apply_standalone_event_plan`
is the single serving workspace application boundary for these plans. It
performs exact input, subject, authority, selected-operation, snapshot, and
once-only preflight; replans canonically with the bound planner; compares the
supplied and canonical terminal; stages writes and receipts on a detached
candidate; and publishes only the canonical outcome through one final state
assignment. The defanged legacy reduced-provenance route is typed,
nonmutating, and unavailable.

The workspace now owns one private mutable state instance under a unique owner
token. Its constructor accepts no caller map, shallow and deep copy are
refused, serialization/reconstruction are refused, and a state owned by one
workspace cannot be published by another. Read methods return immutable or
detached values. Every serving mutation route builds its proposed timeline,
slot, row, index, join, transformation, and receipt changes in detached
candidate collections, validates the expected predecessor state, and publishes
the complete candidate through one state replacement. Empty timeline-shell
installation is part of this boundary. The retained external-sync and direct
slot-replacement predecessors are fail-closed and cannot publish state.

Finish builds a detached candidate and validates an exact bijection among that
candidate's map occurrences, private slots, produced-row drafts, output-key and
occurrence-handle indexes, and declared writable producer population. Each
fallible state-consuming stage receives separate disposable detached state. It
requires exactly one production join per declared writable producer, including
a join with zero output, and rejects missing, duplicate, extra, or stale joins.
After all validation and detached result construction succeed, finish publishes
the unexposed candidate through one final state assignment and becomes
permanent. An unsuccessful finish leaves the active predecessor unchanged and
the workspace open and usable. Every writer checks the finished state before
argument-dependent reads or no-op returns; only detached or immutable read
products remain available afterward.

Finish constructs a fresh serving carrier population. It preserves repeated
occurrences of one source version within that population while reconstructing
the address, timeline, `ProvisionVersion`, IR content tree and attrs, source
expiry/anchor chain, applicability, replay-origin, and sealed-operation carrier
paths. That population is both the returned serving map and the input to the
frozen serving primitive. The
`TimelineFrozenOutputProduct` retains canonical bytes for that primitive, the
placement relation, and every complete-account section. Its inventory names
separate value-map, occurrence-mapping, and output-account schemas, profiles,
preimages, and roots. Product validation reconstructs each final-version
commitment from the product's own serving bytes, reconstructs the complete
address/coordinate population, joins those rows to the value-map and
occurrence-mapping preimages, and rejoins the frozen account sections to the
output-account preimage. `TimelineMapWorkspaceFinishBundle.require_frozen_consistency`
reruns that product validation and compares a fresh serving-map projection to
the frozen serving bytes. The value-map and occurrence-mapping schemas remain
version 1. The output-account root/profile use version 7; the produced-row
section uses version 2, the transformation section uses version 2, the
writer-coordinate section uses version 3, the standalone planning-input
section uses version 2, the standalone-terminal section uses version 5, and
the residual section uses version 3. Produced rows retain the complete
intrinsic final-version preimage needed to reconstruct `row_root`.

Every retained address copy uses one canonical frozen-address algebra; only the
surrounding row shape varies. In wire form, `path` is an exact list of exact
two-element pairs whose `kind` and `label` are exact strings and whose `kind`
is nonempty. `special` is null or one of the complete `FacetKind` wire values:
`""` (`FacetKind.NONE`), `"body"`, `"heading"`, `"intro"`, `"table"`,
`"table_header"`, `"table_body"`, `"repeal_notice"`,
`"editorial_notice"`, `"footnote"`, and `"whole_act"`. `ordinals` is an
exact sparse list of exact integer pairs; every path index is unique and
satisfies `0 <= index < len(path)`, and every ordinal is at least one. `root`
is null or a nonempty exact string. Structural address copies additionally
carry an exact-string `identity_token`; the independent verifier recomputes
the producer token from the path, facet, root, and ordinal fields and compares
it rather than admitting the token by species alone. This algebra is routed
through serving values, value-map preimages, placements, produced rows,
enrichment joins, planning inputs, predecessors, replay origins,
transformations and their origin preimages, writer-coordinate receipts and
their standalone-terminal copies, standalone snapshots/outcomes/writes,
diagnostic and residual findings, and reconciliation rows.

The standalone planning-input section is the only frozen owner of a
standalone planning subject. It retains the exact ordered temporal-event
population as declared occurrence coordinates, producer and occurrence
roots, and full event projections. Each planning-input row joins one event
coordinate to that reconstructed population and defines target statute and
planning policy by fixed equations. The operationless variant contains no
copied authority source or branch context: its source is `event.source`, and
its branch context is the exact source-derived context. The selected-operation
variant retains the declared operation occurrence coordinate and roots,
producer identity, operation id and group, full source, selector-or-group
correspondence, and exact source-derived branch context. Its source-unit,
source-anchor/span/hash, effective, and group fields rejoin the operation
identity derivations. Its occurrence identity is one closed relation. Let
`P` be the committed occurrence-preimage variant with exact effect-id,
source-unit, source-anchor/span/hash, effective-moment, atomic-group,
predecessor, derivation, and unresolved-effect-body members. Predecessor is
an absent/present variant: it is either null or exactly
`{source_statute_id, target, rule_id, source_span}`. In the present variant,
the two identifiers are exact trimmed nonblank strings, target has the exact
address shape, and source span is an exact two-integer list with nonnegative
start and end strictly greater than start. Blank, boundary-whitespace,
zero-length, and reversed values are refused. Derivation is either null or
exactly
`{relation_kind, parent_admitted_occurrence_root}` and rejoins one different
declared operation occurrence.

The unresolved effect-body mapping has an exact 19-member common shape:
`action`, `target`, `payload_digest`, `anchor`, `destination`,
`move_destination`, `applicability`, `effective`, `enacted`, `expires`,
`expires_original`, `commencement_source`, `authority_layer`, `legal_status`,
`branch_id`, `scenario_id`, `text_patch_digest`, `text_split_digest`, and
`parameter_update_digest`. Only `insert_order` and
`range_migration_digest` are conditionally present keys. Mapping-shape closure
is distinct from producer-relation closure: action discriminates the following
sum.

- `insert` permits a null or addressed anchor and an omitted insertion order
  or exactly `sorted_family`, `before_anchor`, or `after_anchor`; destination
  is null, text-patch and text-split digests are empty, and range migration is
  absent. The producer does not require an anchor merely because an insertion
  order is present, so this account makes no stronger implication.
- `renumber` requires a null anchor and absent insertion order, permits a null
  or addressed destination, and permits a text-split digest, a range-migration
  digest, or neither. A range migration requires a destination and is mutually
  exclusive with text split. Text patch is empty.
- `move` requires a destination; anchor is null, insertion order and range
  migration are absent, and both text-rider digests are empty.
- `replace` and `text_patch` permit an empty or populated text-patch digest;
  anchor and destination are null, insertion order and range migration are
  absent, and text split is empty. A `text_patch` action does not require a
  populated typed-patch digest.
- `repeal`, `heading_replace`, and `meta` require null anchor and destination,
  absent insertion order and range migration, and empty text-rider digests.

Every populated digest leaf is a lowercase SHA-256 root. `move_destination`
and `parameter_update_digest` retain their producer value shapes for every
action because the operation algebra imposes no action-family restriction on
them. Authority-layer, legal-status, address-facet, and other scalar
vocabularies retain their existing closure. Applicability instead has
one frozen algebra applied to every retained applicability copy. A projected
row is exactly `(dimension, includes)`, where `dimension` is any non-empty
exact Python `str` (`type(value) is str`), with no territory-only admission
set, and `includes` is empty or a tuple of nonempty exact Python strings equal
to `tuple(sorted(set(includes)))`. Whitespace-only atoms remain valid because
the producer removes only the empty string. Selected-operation and
candidate-state copies are sorted populations under Python Unicode
string/tuple ordering of `(dimension, includes)`; repeated equal rows are
retained with their multiplicity, with no repeated-row refusal and no generic
canonical-JSON-byte row comparator. The intrinsic final-version copy is an
ordered sequence that retains producer order and multiplicity. The producer
selected-operation checker and the independent verifier each enforce this
same row grammar, comparator, and multiplicity rule for every retained copy.
The applicability-adjacent temporal-event scope-predicate copy uses the same
row grammar and retains producer predicate order and multiplicity.
Payload, text-patch,
text-split, parameter-update, and range-migration digest preimages are not
retained here; the verifier closes their value shapes and the stated
action-member relations, not their hidden internal relations. In particular,
`range_migration_digest` does not prove that its first step corresponds to the
outer target/destination, that its steps share a parent, or any other internal
step relation. Those facts are expressly outside this frozen proposition.

The effect body is present exactly when the effect id is empty. Let `C(P)`
remove the variant tag and the null optional effect-body/derivation members,
yielding the producer's canonical occurrence preimage. Let `B(P)` be the
sorted exact population containing
`occurrence_effect_id_missing` iff the effect id is empty,
`occurrence_source_unit_missing` iff the source unit is blank,
`occurrence_effect_moment_missing` iff the effective moment is blank, and
`occurrence_source_anchor_missing` iff the source span is null. The variant is
resolved exactly when `B(P)` is empty. For a resolved variant,
`occurrence_id = operation_identity_hash("occurrence", C(P))`; for an
unresolved variant, `occurrence_id = null`. The retained occurrence id and
residual-code list are non-owning diagnostic projections. The producer closes
its action and predecessor variants before retaining them; the independent
verifier derives those variants and `B(P)` before comparing the diagnostic
projections. Diagnostics neither select a branch nor authorize acceptance.
The verifier reconstructs the operation-occurrence root from
`{identity_schema, effect_id, derived occurrence_id, C(P), B(P)}` before any
declared-producer or planning-reference join. Terminals, writes,
transformations, and writer receipts carry only the canonical planning-input
root. This producer-closure completion changes no committed bytes: the
output-account remains version 7 and the standalone planning-input section
remains version 2. Exact version-6, version-5, version-4, and version-3 account
projections remain pinned rollback witnesses rather than inputs accepted by
the current verifier.

`timeline_output_verification` is the independent frozen-product verification
boundary. It has no runtime import of `timeline_occurrence`: local read-only
primitive-source protocols type the single product argument. Extraction reads
each canonical-byte field and scalar inventory identity exactly once into a
detached carrier, then drops the source carrier references. It does not inspect
class module bindings, slot-descriptor identities, special-method code, or
private capture parameters. Its JSON validation/canonical encoding and SHA-256
binding are defined in the verifier module, not captured from the producer.
Producer and verifier both reject any string or mapping key containing a
Unicode surrogate code point. Canonical JSON retains the historical lowercase
escapes for non-ASCII BMP scalars and emits astral scalars as literal UTF-8, so
admitted Python strings have distinct byte encodings and astral scalars
round-trip without a second spelling.
It recomputes every produced row root, consumes the
produced-row/placement/reconciliation relation as a bijection, assembles
creator/address-stable enrichment edges from the retained initial commitment
to the exact ledger terminal, preserves chronological before/after sequences,
rejoins writer coordinate receipts to transformation endpoints and serving
placements, reconstructs the standalone planning-input relation and joins
every root reference to it, and validates the closed standalone outcome and
residual semantic-detail grammars. Intrinsic final-version variants, snapshot
ownership, replay actions, source authority/status values, output roles, and
address facets are checked against the one canonical frozen-address algebra
stated above, including `FacetKind.NONE`'s empty wire value and all path,
ordinal, and root constraints. Applicability instead has one frozen row
algebra: a row is `(dimension, includes)`, where `dimension` is a nonempty
exact Python `str`, and `includes` is empty or a tuple of nonempty exact
Python strings equal to `tuple(sorted(set(includes)))`. Candidate-state and
selected-operation copies use their existing native tuple population ordering
and retain equal-row multiplicity; intrinsic final-version and temporal-event
copies retain producer sequence order and multiplicity. Structural address
copies independently recompute and compare the fixed identity-token formula.
Mutating a producer-side LawVM function object's code, defaults, keyword
defaults, or mutable closure state therefore cannot mutate the verifier's
functions or bindings.

From those primitives the verifier reconstructs the declared five-partition
population and exactly one production terminal per writable member, including
zero-output joins; typed output subjects and keys; produced occurrences;
complete creator/address enrichment chains and production joins;
sequence-bearing transformations, writer coordinate receipts,
predecessor/successor relations, and occurrence terminal dispositions;
standalone planning inputs reconstructed from ordered full-event projections,
declared event and operation occurrences, the closed resolved/unresolved
operation-identity equations above, selector-or-group correspondence,
source-derived branch context,
target statute, and fixed planning policy; every terminal, write,
transformation, and writer receipt joined to that owner by root;
successor-enrichment creators joined to the
produced owner and exact enrichment edge;
intrinsic final-version commitments and chronological placements; the
serving/value/placement and produced-row/reconciliation bijections; closed
standalone outcome and residual-detail grammars; per-address consumption of
standalone writes and role joins to the exact snapshot and produced successor;
coverage; and the value-map,
occurrence-mapping, and output-account roots. Its result is a typed agreement
or disagreement. It
cannot mutate a serving map, repair a product, authorize replay, select an
event, call the compiler/planner/workspace/finalizer, or act as a second
compiler.

The finite trust boundary is the verifier's reviewed code, its canonical
primitive codec and hash implementation, standard immutable primitives, and
Python interpreter/type machinery. Mutation of the verifier itself, its own
bindings, or common interpreter/type machinery is outside this
software-correctness claim. The hostile battery covers producer-side carrier,
descriptor, special-method, explicit-private-capture, function-object,
transitive-data/tree/cache, and runtime-binding replacements. It pins either a
typed disagreement for an influenced byte or non-influence on the extracted
bytes; it does not claim checker self-protection or interpreter-compromise
resistance.

The retained liveness/influence battery admits a nearest-valid distinct
repeated-looking population, admits the exact Finland recognizer coalescence,
keeps a nearly equal nonauthorized pair as a producer collision, rejects
position-only disambiguation, and rejects a coalescence account that drops its
coalesced input. These are software-correctness controls for non-vacuity and
conservation; they do not broaden the coalescence manifest.

Cross-address timeline snapshots are canonicalized by the checked canonical
address projection before a standalone-event planning request is formed.
Snapshot-root, planner-outcome, and frozen-account projections also canonicalize
cross-address snapshots and address outcomes. Writer coordinate receipts are
sorted by their canonical projection, and enrichment changed-field sets use
the fixed `expires`, `variant_kind` order. Per-timeline version chronology and
the planner's ordered write and receipt relation are not reordered.
Standalone-event diagnostics committed by the output account carry one of
three closed semantic-detail variants: an event fact; a candidate-selection
conflict with canonical rows pairing source commitment, content commitment,
operation sequence, expiry, applicability, visible replay origin, and shared
effective/enacted/variant facts; or an expected/observed comparison.
Presentation messages remain outside the root preimage.

The output-identity projection now separates closed value and occurrence facts
from compatibility and account evidence. A final version commits the
incumbent text-only content fingerprint, its
effective/enacted/expiry interval, variant and applicability status, snapshot
ownership, the replay origin's semantic action/address/effective facts, and a
closed source occurrence: source unit, exact anchor, effective moment,
authority/status layer, branch, and scenario. Source raw text, title,
correction/commencement presentation, source expiry explanation, and expected
apply count remain in the full carrier/account projection and do not remint the
version occurrence. `ProvisionVersion.operation_sequence` and
`ProvisionWriteOrigin.op_id` likewise enumerate an incumbent compile and are
excluded. The mutable workspace retains the exact landed `ProvisionVersion`
objects during construction. The frozen-product finish boundary reconstructs
the enumerated nested carrier paths above. Ordinary compilation and a mutable
workspace before this boundary retain their incumbent sharing model; this
change does not introduce detached-copy semantics there.

The text-only content fingerprint does not commit attrs or structure when
flattened text is unchanged. The internal complete-version-index account emits
a fixed typed residual naming those omitted dimensions and the legal-state
value program owner. That residual is excluded from the incumbent complete
index and product digest preimages, so it records a nonclaim rather than
performing a root cutover. Enrichment admission and changed-field accounting
compare the full canonical version projection; indexed-version membership
joins only by the derived final-version root.

The enforced step-3 boundary is the classified timeline identity, enrichment,
validation, and committed absence-version comparison graph. Every module helper
in its declared closed set of
semantic projections, roots, builders, comparisons, validators, wire
projectors, and candidate/result carriers is resolved by a module-definition
expression or a bare definition-time default before the owning body can run.
When another owner resolves a classified class method or property, it captures
the underlying function directly: a method function, a property's `fget`, or a
classmethod's `__func__`. The member descriptor is not traversed at call time.
The candidate, input-account, complete-input, policy, plan, base-seed, and
pre-execution member wrappers that have module-function counterparts delegate
to those captured functions. The complete-index property delegates through a
definition-time capture of the module-level
`_timeline_complete_version_index_account_root`; production has no read of the
property, so that module function is the canonical reliance read path. Root
construction in that graph reaches the checked `timeline_identity_hash` owner,
which captures its exact-projection guard, canonical serializer, and SHA-256
constructor; the guard captures its mapping iterator and typed refusal
constructor.

The projection waists on this path are audited through their primitive carrier
fields. Source anchors require the exact captured `SourceAnchor` type and are
projected directly, without calling `SourceAnchor.as_jsonable`. IR payloads
require the exact captured `IRNode` type and invoke the captured underlying
`IRNode.to_jsonable_dict` function, whose recursion is local and whose semantic
defaults are captured. Execution-authorization and range-migration projections
require their captured exact types and invoke captured underlying projector
functions; the range-migration projector in turn captures the step projector.
The compilation-input base projector reads exact `IRStatute` fields and uses
the closed IR projector for body and supplements rather than dispatching the
statute method. Candidate-history and input-source anchor projections use the
same direct source-anchor projector. The absence-version state root is another
closed waist: it captures its schema and identity-hash owner, requires an exact
`ProvisionVersion`, and captures the content, source, expiry-override, source-
anchor, scope-predicate, replay-origin, and address projectors. Those projectors
require their exact carrier types and either read primitive fields directly or,
for content, reach the already captured underlying IR function. The
compile-owned `TimelineAbsenceWriteBinding.from_version` producer and the
`admit_replay_bound_absences` materialization consumer both capture that same
root function, and the binding collector captures the producer's underlying
function. At the serving boundary, `compile_timelines_ex` captures
`absence_write_bindings_from_timelines`, while `materialize_pit_ex` captures
the timeline module's `_admit_replay_bound_absences` import of
`admit_replay_bound_absences`. The compile-to-materialize absence chain is
therefore captured end to end at those two named call sites against subsequent
replacement of the audited module bindings: collector, producer, comparison
root, consumer, and their audited projectors. This boundary does not cover an
explicit replacement passed through a private capture parameter or mutation of
an already captured function object. Within that boundary, replacing an
audited function or projector binding between compilation and materialization
cannot split the committed comparison.
The compilation-input operation/authorization and materialization operation-
comparison routes likewise capture their corresponding out-of-module builders
and projectors. These are the audited-to-primitives waists for this step-3
claim.

A mechanical source ratchet parses every Core `timeline*.py` module. It derives
the module-level root, projection, builder, comparison, validator,
identity-hash, `*_wire`/`_wire`, `from_legacy`, and `from_version` naming surface
and matching methods and properties from every module-level class. Every derived
module name and qualified member name must be either in the corresponding
closed set or in an explicit per-name exclusion with a non-step-3 rationale;
stale exclusions fail the ratchet. The same ratchet refuses call-time loads and
imports of closed helpers, call-time instance-member resolution, nested-time
resolution, unclassified renamed imports, module-scope helper aliases, wrapped
or container-valued helper defaults, and dynamic `getattr`/namespace lookups.
A renamed route-owner import is permitted only when its bound name is
independently in the closed helper set, so call-time use of that alias remains
subject to the same refusal. Other renamed closed-helper imports remain
refused. A same-name import re-export and a bare name, method function,
property `fget`, or classmethod `__func__` as the complete default value remain
permitted definition-time bindings. It also derives the uppercase semantic
schema/constant surface of each step-3 module and refuses a closed function or
member body that reads one of those module bindings unless the value is bound
as a definition-time parameter default. Thus schemas, rule identifiers,
residual tuples, and disposition maps that enter step-3 identity or wire bytes
are captured rather than read through the live module namespace. The ratchet
also enumerates the closed projection-sweep route owners across the timeline
modules and the execution-subject projector module. Every declared module
route, every imported binding of such a route in the scanned modules, and every
declared qualified-member route must structurally belong to its corresponding
closed set. Declaring a route or importing it under a new name therefore also
enables caller-side call-time-load enforcement. The ratchet refuses a closed
route or closed delegate that directly calls, or captures as a default, an
excluded module-helper name or excluded qualified member, including through a
simple alias or renamed import. A route cannot therefore be reported closed
while its caller remains live or a direct dependency remains in the exclusion
ledger. This source check does not claim type inference for an instance
expression or transitive interpreter closure.

The corrected exclusion ledger retains thirteen module names limited to
PIT/materialization, absence-state integrity, lineage decoding, post-output
invariant diagnostics, generic choice validation, or selection-query
validation. `_require_text` and the committed absence-version projection family
are not among them: they are closed helpers on the routes described above. Six
additional wire-named
module exclusions cover only post-output materialization or absence
projections, and five qualified-member exclusions cover only materialization,
absence, result-transport, or diagnostic presentation members. This property
does not classify arbitrary names outside the derived naming surface.

Construction-mechanism replacement remains outside the producer-side step-3
claim. Generated dataclass `__init__` functions resolve `self.__post_init__`
through the class, and generated equality is still used by selected
joined-account and plan-event validation checks. The independent frozen-output
verifier does not use carrier special methods or module-level carrier-class
bindings during extraction, so replacing either after product construction has
no influence on the byte-level verdict. A replaced field descriptor can affect
its one explicit field read; any resulting byte is checked against the complete
canonical preimages, reconstruction joins, closed grammars, chain assembly,
sequence relations, bijections, and roots. Agreement requires all of those
independent checks; mutually consistent supplied roots alone are insufficient.
The verifier reconstructs carrier
constraints and account roots from the extracted canonical primitives without
invoking the incumbent constructors, planner, executor, finalizer, or producer
equality as proof. At the frozen-product boundary,
post-finish replacement of a source IR child's text cannot change the returned
serving graph, its reprojection, or the frozen bytes and roots. Replacement of
the returned serving IR child's text leaves the already frozen bytes and roots
unchanged, while `TimelineMapWorkspaceFinishBundle.require_frozen_consistency`
rejects the new reprojection. This check covers fields represented by the
serving primitive; the text-only content-fingerprint nonclaim still applies to
attrs and structure when flattened text is unchanged. Changing `__slots__`
metadata after class creation remains below the repository reliance gate
because it does not reconfigure the
already-created layout. Mutation of a producer-side captured function object's
code, defaults, keyword defaults, or closure storage is covered by the
independent verifier battery: the producer can construct a conflicting
primitive/root claim, but the verifier's separately defined codec, hash,
formulas, and relation checks return a typed disagreement. Mutation of the
verifier itself or common interpreter/type machinery remains outside the
claim. The workspace-wide exclusive-writer, workspace-aliasing,
detached-product, separate-root, and independent-verification contracts are
accepted. Arbitrary transitive replacement of
out-of-module callable, class-member, or data bindings beyond the projection
waists audited above is also outside the producer-side cut. The independent
verifier closes the frozen-product output proposition by recomputing identities
from primitive subjects in a separate module and binding environment; it does
not recursively close every mutable in-process namespace. Ordinary
module data not selected by the semantic constant surface likewise carries no
step-3 closure claim unless it is one of the explicitly audited projection-waist
dependencies above.

Operation producer roots are derived once for the complete declared operation
population by the canonical effect/occurrence owner. Each population row
receives the production builder's frozen candidate identity, producer
projection, and root. Its validator then rederives the complete
`OperationIdentityProjection` and `OperationProducerIdentityProjection` from
the exact `LegalOperation`, admitted derivation, and retained derivation
residuals. The freeze chain, payload and range projections, effect and
occurrence method bodies, producer schema, and preimage helpers on that
classified validation graph are captured at definition time. Within that
graph, its audited leaves are builtins, standard-library objects, and the
explicitly selected `lawvm.substrate` canonical serializer/hash; this does not
extend the claim to the ratchet's named exclusions or to arbitrary names
outside its derived surface. Neither supplied projection is an input to
recomputation. Named comparisons then compare supplied and recomputed
operation identities by canonical projection and producer identities by
canonical projection plus the derived producer root; generated dataclass
equality is not the semantic decision. Projected strings and integers are
exact on the reviewed operation body/rider, base-seed, temporal-event,
replay-origin, final-output, derivation, and Finland temporary-scope routes;
addresses on those routes pass an exact-scalar projection check. Derivation parent-target and
source-cohort proof joins use named canonical comparisons as well. Production
remains inspectable, so rebinding a producer helper can only create a candidate
that the closed row recomputation refuses. Admission consumes the validated
stored root verbatim.
Changing only `op_id` or sequence cannot create another producer. The
production boundary and plan both consume that same population identity,
including for a blank legacy `op_id`.

If effect identity is unresolved, the producer preimage commits the already
typed and recomputable `EffectIdentityBody` facts. Failed canonical bytes and
their diagnostic vocabulary remain evidence rather than producer distinction.
If two inputs are still indistinguishable, production refuses the repeated
producer root and the plan records the same collision class.

Draft construction and `TimelineProducedVersionRow` each reach output-key
construction through a definition-time-captured `_compute_output_key`
reference. The address projector, subject-root computation, role/type helper,
row identity/root functions, final-version content hash dependency, exact
carrier classes, and schemas on this classified validation graph are likewise
captured. Within that graph, the audited leaves are builtins,
standard-library objects, and the selected `lawvm.substrate` canonical
serializer/hash; the ratchet's exclusions and names outside its derived
surface remain outside this statement. The final row
independently cross-checks the key's producer root, role, subject identity
root, canonical address projection, and final-version root against its own
fields. Subject admission compares the derived subject root and supplied-key
admission compares the derived key root, rather than generated carrier
equality. Address identity projection refuses non-exact string and integer
components, including boolean ordinals.
The input, intrinsic, and ordered temporal-event roots commit kind and temporal
bounds, binding/group facts, activation rule, exact selector and checked scope,
derived-intent witness, and source facts, but not enumerated `event_id`.
Exact-scope membership compares canonical address projections and refuses a
non-exact address before it can gate a landed write.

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
each recomputed from facts committed in that preimage; the missing-effect case
now includes its typed effect body.
The two `1993/1709` Finland suffix stages bind different parent relations and
remain distinct; an exact repeated stage binds the same relation and collides.

Duplicate operation-group expiry emissions are coalesced at the emission
surface by `TemporaryEventCoalescenceResult`, which validates the exact input
object population against retained plus coalesced emissions and requires its
accounts and representative residuals to exactly partition only duplicate
operation-group expiry facts. The coalescer, both account carriers, and the
result partition validator capture the exact event-fact projector at definition
time, so rebinding its module symbol cannot recast commencement as expiry.
They use one named canonical-projection comparison for complete event facts;
generated `TemporaryEventFact` equality does not authorize coalescence.
Temporary target-scope binding uses the canonical address projection, and an
address with a non-exact projected scalar is refused before it can enter a
coalescence group.

When an exact `LegalOperation` exists, `TemporaryEventEmission` binds the
source-row compatibility id, event source object, exact target scope, owned
group and temporal facts, and event-id shape to that operation. When no exact
operation exists at this boundary, the source row must carry a blank
compatibility id and representative ordering omits both that unproved
discriminator and the event id. This emission carrier alone does not establish
writer selection. The accepted planning request binds its event to the exact
selected operation occurrence or operationless writer subject, exact external
target-statute and amendment context, and typed authority-selection row before
any standalone-event write. The declared canonical-max policy may
coalesce only when the maximal proved key is unique. Equal maximal keys do not
select by position: every input stays retained and a typed blocking residual
records the unresolved compatibility decision. For intrinsically equal
emission objects, reversing their input order yields an equal validated result
carrier.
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
timeline, row, and join before staging a detached candidate, then publishes the
candidate through the single state-replacement boundary with no overridable
dispatch. Private occurrence handles remain construction-time workspace
coordinates with no root, codec, or retained field.

The audited output carriers validate every direct identity-bearing scalar
against its declared exact species. Candidate address and source-anchor JSON
fields additionally validate their closed shapes and nested scalar species.
Finalization derives production input and terminal roots from each retained
typed producer and rejoins its final rows to the ledger. A produced row root
commits the intrinsic root of its landed initial version. Every retained
enrichment is validated as an exact before/after version chain from that
initial version, under one creator and checked canonical address, and is
charged to its retained temporal-event producer. The full version projection
captures applicability, replay-origin, content-hash, and complete source
projection at definition time; the enrichment projector, changed-field
derivation, and workspace capture the rest of that validation path.
Ledger-to-map reconciliation first checks every mapping key against its
`ProvisionTimeline.address` by canonical projection bytes, then compares exact
canonical address/version-projection multiplicities, so each terminal
after-version rejoins the corresponding serving version projection.
The legacy display/event address token remains byte-compatible but is
non-injective for delimiter-bearing labels and does not decide these joins.

It is still transitional for three scoped reasons:

1. equal known effect bodies can accompany different unavailable bytes. Those
   rows retain unresolved-effect diagnostics and are refused by the serving
   compiler or repeated-producer check; the known body does not prove a
   distinct producer;
2. the text-only content root excludes structural and attribute dimensions;
   their typed residual and later legal-state-value owner remain unchanged;
3. later contract work still owns deletion of the defanged predecessor routes, publication
   of one current contract, and the recorded predecessor dispositions.

Relevant implementation centers:

- `src/lawvm/core/timeline.py`
- `src/lawvm/core/timeline_occurrence.py`
- `src/lawvm/core/timeline_output_verification.py`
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
