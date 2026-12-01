> **Status (2026-08-24):** Current. Normative map + descriptive inventory. Active entries
> below resolve in this tree. Names inherited from older internal indexes whose files are absent
> are isolated in “Unavailable historical references” and carry no authority.

# LawVM Spec Index

Status: current public/spec index for the v0.1 release line.
Kind: normative map plus compact descriptive inventory.

This file points to the documents that should be treated as current for the
public v0.1 release line. Historical internal work queues, investigation
packets, and dated design evidence do not become current authority merely by
remaining in the repository.

## Spec Kinds

LawVM separates three kinds of documents:

- **Normative:** cleanroom contracts and phase boundaries. These define the
  target architecture.
- **Descriptive:** current implementation state, migration seams, and active
  frontend status.
- **Explanatory:** theory, design rationale, and long-term proof direction.

If a new idea changes the target, update a normative spec. If it documents
current implementation reality, update a descriptive note. If it only motivates
the architecture, keep it explanatory.

## Release-Facing Docs

- [../RELEASE_V0_1.md](../RELEASE_V0_1.md)
- [../ROADMAP.md](../ROADMAP.md)
- [../ROADMAP_V0_1.md](../ROADMAP_V0_1.md)
- [../ROADMAP_V1_0.md](../ROADMAP_V1_0.md)
- [../CHANGELOG.md](../CHANGELOG.md)
- [../docs/getting-started.md](../docs/getting-started.md)
- [../docs/open-law-demo.md](../docs/open-law-demo.md)
- [../docs/benchmark-methodology.md](../docs/benchmark-methodology.md)
- [../docs/jurisdictions.md](../docs/jurisdictions.md)
- [../docs/security-privacy.md](../docs/security-privacy.md)
- [../README.md](../README.md)

## Normative Core

- [LAWVM_CONSTITUTION.md](LAWVM_CONSTITUTION.md)
- [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md) — the canonical
  pipeline vocabulary and coarse ten-waist constitution: no silent drop,
  guess, authority promotion, or representation regression; six type-distinct
  planes; total accounting; guard liveness; exact process-local admission; and
  proposition-specific computation/account/check discipline under one common
  lifecycle. Certificates are concrete products, not a universal result
  carrier. Backlog measured against it:
  `ARCHITECTURE_LEAK_LEDGER.md`.
- [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md) — **current normative
  architecture**, authority: detailed proposition and phase-owner handoffs;
  owner: LawVM semantic architecture; review base `941023cf2`; successor:
  none. It is the maintained synthesis for candidate-neutral compiler-source
  requirements and selection, exact source reads, base origin,
  source-compilation plan/unit/program, compiled occurrence, planning, exact
  binding, admission,
  transition, closed legal state, lineage, legal absence, timeline
  output/freeze, materialization, checked legal-expression relations,
  checking, sealing, and outward claims. It
  does not claim the target is already implemented.
- [LAWVM_TIMELINE_OUTPUT_CONTRACT.md](LAWVM_TIMELINE_OUTPUT_CONTRACT.md) —
  current normative implementation owner for the bounded raw ops-first
  timeline-output freeze: five-arm producer denominator, exclusive workspace
  writer, closed transformation algebra, three root domains, independent
  positive verification, collision/coalescence rules, serving scope, and
  explicit later-program nonclaims
- [LAWVM_LEGAL_STATE_VALUE_PROGRAM.md](LAWVM_LEGAL_STATE_VALUE_PROGRAM.md) —
  current normative legal-state-value subowner: exact value domain distinct
  from qualified history head, closed address- and identity-bearing profiles,
  complete legal forest/topology and component product, finite
  positive-negative occupancy, domain-separated roots and equalities, nominal
  produced/withheld/unavailable/contradicted closure, independent checking,
  four production modes, and bounded UK table-geometry migration
- [LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md) — current
  normative legal-topology subowner: exact source topology, total
  source-to-legal interpretation, ordered legal locus forests distinct from
  occupancy and identity, action-specific topology consequences,
  topology-consuming materialization, one-way publication topology,
  independent checker cuts, Finland-first migration, and predecessor deletion
- [LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md) —
  current normative compiler-source-selection subowner: candidate-neutral
  requirements, exact checkpoint and candidate-universe closure, total
  candidate/requirement/group dispositions, immutable selected source sets,
  selected-source identity distinct from complete decision identity, exact
  no-reselection reads with same-revision physical-replica failover only,
  immutable compiler-input consumption binding, four independent checker cuts,
  currentness separation, Finland-first cutover, and predecessor deletion
- [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md) —
  current normative source-compilation subowner: complete selected-source plan,
  proposition-specific source-unit computations, formula/member/output
  conservation, immutable frontend-local whole-work program and account,
  contextual state-read evacuation, independent checks, and the handoff to
  effective-time planning without source-order legal mutation
- [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md) — current
  normative base-origin subowner: exact base-source roles and compartments,
  total source-to-legal elaboration, source-gap preservation, distinct
  enactment-genesis and imported-snapshot computations, checked base origin,
  planner-owned initial-history handoff, one-way incumbent projections,
  independent source-set/elaboration/state/mode/projection checks, and Finland
  predecessor/cutover discipline
- [LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md) —
  current normative effective-time-planning subowner: exact actual or scenario
  history domain, knowledge checkpoint distinct from legal time, complete
  member/relation/wave/group/contribution accounting, intrinsic temporal-rule
  joins, partial order distinct from linearization, conservative binding
  envelopes distinct from exact candidates, nominal outcomes, independent
  checking, and in-place incumbent-planner replacement
- [LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md) —
  current normative exact-transition subowner: complete immediate-prestate
  candidate population, exact binding, stack-local one-shot admission, one
  witnessed mutation owner, private candidate workspace, atomic structural/
  identity/negative consequences, rollback, nominal computation, independent
  checking, and Finland exact-Replace convergence
- [LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md) —
  current normative legal-negative-state subowner: address vacancy and
  incarnation closure remain distinct; its first target is a frontend-local
  exact permanent-repeal family that atomically produces checked
  address-locus negative state, projects it into the incumbent history, and
  cuts PIT over without null-content/tombstone/source/operation reach-back.
  The incumbent remains serving; first-family implementation, identity
  strengthening, and Core promotion remain gated
- [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md) — current
  normative computation-lifecycle subowner: exact claim and producer identity,
  proposition-nominal outcomes/accounts/checks, computation references,
  assurance seals distinct from retained bytes, exact-context reuse, boundary
  storage, one-way compatibility projections, and family-by-family cutover
- [LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md) — current
  normative dependency-closure and incremental-reconstruction subowner:
  stage-owned closed requirements, semantic/freshness/artifact separation,
  current closure accounts, contract qualification, exact checked reuse,
  conservative invalidation, current/prior unit accounting, fresh aggregate
  reconstruction, and non-authorizing incremental plans
- [LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md) —
  normative selected-state subowner: closed legal-PIT request and frozen
  history subject, total locus/candidate selection, immutable selected-state
  cut, overlap-partitioned snapshot relations, pure legal-state assembly,
  completed/withheld/unavailable outcomes, independent checking, in-place
  serving-family convergence, and the publication firewall
- [CANONICAL_OP_SEMANTICS.md](CANONICAL_OP_SEMANTICS.md) — normative
  operation/effect-model subowner: compiled occurrences close source-derived
  action, payload, target, and temporal claims but do not themselves authorize
  transition
- [LAWVM_PROOF_SURFACES.md](LAWVM_PROOF_SURFACES.md)
- [REPLAY_INVARIANTS_AND_FAILURE_MODEL.md](REPLAY_INVARIANTS_AND_FAILURE_MODEL.md)
- [CONFORMANCE_CORPUS.md](CONFORMANCE_CORPUS.md)
- [SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md](SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md)
- [CROSS_JURISDICTION_ARCHITECTURE.md](CROSS_JURISDICTION_ARCHITECTURE.md) —
  normative portable/parameterized/frontend-local split; source-language plans,
  source-unit computations, whole-work programs, and the first exact
  permanent-repeal negative consequence stay frontend-local until a second
  maintained frontend proves a shared proposition
- [SEAM_SPEC_PROVISION_STATE.md](SEAM_SPEC_PROVISION_STATE.md)
- [SEAM_SPEC_PROVISION_STATE_V05.md](SEAM_SPEC_PROVISION_STATE_V05.md) — draft extension for exact occupancy evidence
- [CERTIFICATE_SCHEMA_V0.md](CERTIFICATE_SCHEMA_V0.md) — product-specific
  temporal-dossier certificate, hash hierarchy, residue honesty, and checker v0
  contract; it is not the universal semantic-spine carrier
- CERTIFIED_TREE_TRANSITION_TRACE_V0.md — replayable transition grammar: base tree, content blobs, action semantics, state-root/checkpoint semantics
- [APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md](APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md) — the semantic apply waist: ScopedTargetResolver/ResolverBinding, fallback rungs, WriteReceipt, ObservedWriteAudit, occupancy contract, transition-leaf production
- [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md) —
  normative contract separating non-granting assessment, neutral account/validation/
  reconstruction, isolated dry-run/adjudication evidence, and exact-head process-local admission
- [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md) — current
  normative owner for relation-first established/imported/unresolved identity
  subjects, exact-locus horizon-limited base bootstrap, nominal imported and
  transition-produced version/assignment occurrences, same-slot Replace
  continuity, stable address-assignment references and complete occupancy,
  atomic checked reassignment, ordered assignment-history rather than timeless
  address-DAG identity, separate current identity state and history,
  selection-only PIT handoff, and total identity-scheme crosswalks
- [PUBLIC_SCHEMA_PLANE_REGISTRY.md](PUBLIC_SCHEMA_PLANE_REGISTRY.md) — normative target requiring
  every public schema to declare one plane, authority semantics, canonical roots, coverage,
  rebuild/import behavior, compatibility, sensitivity, and deterministic ownership; the
  2026-08-11 owner-frontier audit is recorded in §9 and remains blocked pending ratified
  descriptor/crosswalk ownership
- [DISCIPLINE_GATES.md](DISCIPLINE_GATES.md) — normative (cited by AGENTS.md §4)
- [QUOTED_ANNOTATION_PEP649_POLICY.md](QUOTED_ANNOTATION_PEP649_POLICY.md) — descriptive Python 3.14 / PEP 649 annotation floor: no PEP 563, no blanket UP037/UP040, `# pep649-forward-ref:` for intentional quotes
- [LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md](LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md) —
  normative Python language/execution profile (**edition 0.9
  publication-candidate** toward **LawVM Python standard 1.0**): greenfield
  mandate, hard-zero semantic mechanisms, deep ownership, population/order/
  identity discipline, exact failures, codec lifecycle (PY-504), atomic
  retained publish (PY-715), boundary containment, tooling non-authority,
  capability-level change control (§10.2), edition identity (§10.5). Suite
  companions below.
- [LAWVM_PYTHON_REFERENCE_PROFILE.md](LAWVM_PYTHON_REFERENCE_PROFILE.md) —
  LawVM path→profile assignment, runtime floor, noun mapping, exception
  register location, and honest **targets** conformance claim
- [LAWVM_PYTHON_CONFORMANCE.md](LAWVM_PYTHON_CONFORMANCE.md) — claim classes
  (strict / qualified / targets), evidence, machine record shape
- [LAWVM_PYTHON_RATIONALE.md](LAWVM_PYTHON_RATIONALE.md) — informative why /
  rejected alternatives (no independent MUST)
- [LAWVM_PYTHON_VERIFICATION_EXTENSION.md](LAWVM_PYTHON_VERIFICATION_EXTENSION.md) —
  experimental Contract IR / formal-check programme (extension 0.2; not
  frozen for 1.0): proof-strength/result separation, total typed projections,
  technique routing, proposition-local qualification, retained solver
  artifacts, and bounded first pilots without replay or serving authority
- [LAWVM_PYTHON_ENFORCEMENT_SPEC.md](LAWVM_PYTHON_ENFORCEMENT_SPEC.md) —
  enforcement mapping for profile assignment, specialized hard-zero gates,
  exact exceptions, guard liveness, whole-graph CI, and capability-level rule
  change control
- [SEMANTIC_RELEASE_HYGIENE.md](SEMANTIC_RELEASE_HYGIENE.md) — normative integration/release contract for durable domain vocabulary, current prose, notes promotion, canonical cutover closure, truthful commit narrative, bounded semantic review, and the hard boundary between deterministic gates and reviewer judgment
- [UNIFIED_BENCH_CONTRACT.md](UNIFIED_BENCH_CONTRACT.md) — normative (cited by AGENTS.md §4)
- [FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md](FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md) — compatibility appendix: the frozen output contract of the retired `johtolause/surface_parse.py` (deleted 2026-11-29), which `johtolause/grammar/` still reproduces

## Finland Reference Frontend

- [FINLAND_FRONTEND_ELABORATION_ARCHITECTURE.md](FINLAND_FRONTEND_ELABORATION_ARCHITECTURE.md) —
  normative Finland source/surface elaboration and compilation handoff:
  state-free source compilation, explicit contextual binding requirements, and
  separate planning/binding/admission/transition owners
- [FINLAND_CLAUSE_AST_SPEC.md](FINLAND_CLAUSE_AST_SPEC.md)
- [FINLAND_PAYLOAD_IR_SPEC.md](FINLAND_PAYLOAD_IR_SPEC.md)
- [FINLAND_XML_INGEST_ONLY_SOURCE_MODEL.md](FINLAND_XML_INGEST_ONLY_SOURCE_MODEL.md)
- [FINLAND_ELABORATED_GROUP_SPEC.md](FINLAND_ELABORATED_GROUP_SPEC.md) —
  normative group-local source/payload ownership before nominal source-unit
  compilation
- [FINLAND_SPARSE_SUBSECTION_SLOT_SPEC.md](FINLAND_SPARSE_SUBSECTION_SLOT_SPEC.md)
- [FI_AMENDMENT_DRAFTING_GRAMMAR.md](FI_AMENDMENT_DRAFTING_GRAMMAR.md) — best-practice johtolause drafting guide derived from the per-rule register tiers (32 canonical / 7 accepted / 22 discouraged / 5 archaic)

## Other Frontends

- [../jurisdictions/us/spec/US_NONPOSITIVE_TITLES.md](../jurisdictions/us/spec/US_NONPOSITIVE_TITLES.md) —
  current U.S.-local normative target plus descriptive predecessor/evidence
  owner for non-positive-law underlying-Act state, complete
  codification/classification relation accounting, Code-expression projection,
  qualification, consumer cutover, and deletion of direct editorial
  classification-to-USC mutation authority
- [FRONTEND_MATURITY_BY_WAIST.md](FRONTEND_MATURITY_BY_WAIST.md) — conservative
  cross-jurisdiction implementation account by typed waist, with explicit controlling limitations
  and the hardest next boundary for every frontend/domain
- [SWITZERLAND_NATIVE_MULTILINGUAL_FRONTEND_PLAN.md](SWITZERLAND_NATIVE_MULTILINGUAL_FRONTEND_PLAN.md) —
  non-normative implementation handoff for three independent DE/FR/IT
  expression lanes, n-ary alignment/admission, source-corpus repair, staged dry-run
  promotion, and agent ownership boundaries; it makes no replay or corpus-coverage claim
- [POLAND_FRONTEND_START_2026-08-11.md](POLAND_FRONTEND_START_2026-08-11.md) — Poland source-first frontend status and handoff
  acquisition, typed v1 clause/lowering/replay vertical, and residual frontier
- [POLAND_IMPLEMENTATION_PLAN.md](POLAND_IMPLEMENTATION_PLAN.md) — active
  execution tracker for the Poland blueprint, archive-account evidence, pilot
  identifiers, gates, and remaining source/grammar frontier
- [UK_FRONTEND_ELABORATION_ARCHITECTURE.md](UK_FRONTEND_ELABORATION_ARCHITECTURE.md)
- [UK_REPLAY_REGIME_CONTRACT.md](UK_REPLAY_REGIME_CONTRACT.md)
- [UK_TOTALITY_REVIEW_LEDGER.md](UK_TOTALITY_REVIEW_LEDGER.md) — descriptive,
  living UK review/evidence account: ranked invariant and coverage findings,
  cohesive closure commits, verification, and manual/oracle frontiers
- [OPEN_LAW_FRONTEND_SPEC.md](OPEN_LAW_FRONTEND_SPEC.md)

## Evidence and Verification

- [VERIFICATION_PROPERTY_MAP.md](VERIFICATION_PROPERTY_MAP.md)
- [CORPUS_REPLAY_EVIDENCE_CONTRACT.md](CORPUS_REPLAY_EVIDENCE_CONTRACT.md)
- [JURISDICTION_CLI_TOOLING_CONTRACT.md](JURISDICTION_CLI_TOOLING_CONTRACT.md)
- [ACCIDENTAL_COMPLEXITY_TEST_EVIDENCE_CENSUS_2026-08-11.md](ACCIDENTAL_COMPLEXITY_TEST_EVIDENCE_CENSUS_2026-08-11.md) — descriptive E1 test-evidence census; observation-only and retains unclassified residuals
- [ACCIDENTAL_COMPLEXITY_E2_FI_MUTATION_MATRIX_2026-08-11.md](ACCIDENTAL_COMPLEXITY_E2_FI_MUTATION_MATRIX_2026-08-11.md) — descriptive E2 FI mutation matrix; witness-linked and retains manual frontiers
- [ACCIDENTAL_COMPLEXITY_F1_WHOLE_SECTION_MUTATION_MATRIX_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F1_WHOLE_SECTION_MUTATION_MATRIX_2026-08-11.md) — descriptive F1 apply mutation account; observation-only, witness-linked, and retains receipt/precedence/sparse/representation frontiers
- [ACCIDENTAL_COMPLEXITY_E3_FI_BATCH_ACCOUNTING_2026-08-11.md](ACCIDENTAL_COMPLEXITY_E3_FI_BATCH_ACCOUNTING_2026-08-11.md) — descriptive E3 FI capture-batch account; records population, bounded selection, stable witnesses, and typed availability/outcomes
- [ACCIDENTAL_COMPLEXITY_A1_GUARD_DRILL_CENSUS_2026-08-11.md](ACCIDENTAL_COMPLEXITY_A1_GUARD_DRILL_CENSUS_2026-08-11.md) — descriptive A1 prerequisite census; records the repeated FI apply-drill seam without granting harness or replay authority
- [ACCIDENTAL_COMPLEXITY_A2_RULE_RESTATEMENT_INVENTORY_2026-08-11.md](ACCIDENTAL_COMPLEXITY_A2_RULE_RESTATEMENT_INVENTORY_2026-08-11.md) — descriptive A2 owner-selection inventory; maps FI finding restatement surfaces without minting a second registry or authority spine
- [ACCIDENTAL_COMPLEXITY_C1_FI_COMPATIBILITY_LANE_INVENTORY_2026-08-11.md](ACCIDENTAL_COMPLEXITY_C1_FI_COMPATIBILITY_LANE_INVENTORY_2026-08-11.md) — descriptive C1 compatibility account; records the retired FI field-dispatch predecessor and remaining AmendmentOp/ResolvedOp consumers without deleting live shells
- [ACCIDENTAL_COMPLEXITY_C1_FI_INGEST_SHIM_RETIREMENT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_C1_FI_INGEST_SHIM_RETIREMENT_2026-08-12.md) — C1 zero-consumer deletion account; retires the Track-A FI source-document and neutral-ingest forwarding shims after canonical-import parity
- [ACCIDENTAL_COMPLEXITY_O1_SOURCE_ROOT_CACHE_RENT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_SOURCE_ROOT_CACHE_RENT_2026-08-11.md) — descriptive O1 cache-rent account; records UK source-root cache ownership and eviction evidence without claiming measured performance payoff
- [ACCIDENTAL_COMPLEXITY_O1_MODULE_ROLE_RATCHET_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_MODULE_ROLE_RATCHET_ACCOUNT_2026-08-11.md) — descriptive O1 module-role account; records the FI batch frontier ownership, monotone dead-code ratchet, and determinism-firewall evidence without production wiring or baseline growth
- [ACCIDENTAL_COMPLEXITY_O1_CTSF_CACHE_RENT_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_CTSF_CACHE_RENT_ACCOUNT_2026-08-11.md) — descriptive O1 cache-rent account; records CTSF default-corpus consumers, historical wall/RSS payoff, cold-cache contract, and corpus-absent guard liveness without baseline or replay changes
- [ACCIDENTAL_COMPLEXITY_O1_EU_NICKNAME_TOOL_RETIREMENT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_EU_NICKNAME_TOOL_RETIREMENT_2026-08-11.md) — O1 zero-consumer deletion account; retires the unregistered EU-nickname candidate harvester while retaining the curated registry and resolver
- [ACCIDENTAL_COMPLEXITY_O1_PERFORMANCE_ARTIFACT_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_PERFORMANCE_ARTIFACT_ACCOUNT_2026-08-11.md) — descriptive O1 formal-artifact account; maps dossier/manifest/stage-CAS consumers, six-plane/reference parity contracts, and time-bounded archival ownership without production wiring or deletion
- [ACCIDENTAL_COMPLEXITY_O1_TOOL_FRONTIERS_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_TOOL_FRONTIERS_ACCOUNT_2026-08-11.md) — descriptive O1 tooling account; maps FI vision-canary, temporal-holdout, and HE masking frontiers to bounded tests/CLI contracts without production wiring or replay authority
- [ACCIDENTAL_COMPLEXITY_O1_PROVENANCE_REPORT_RETIREMENT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_PROVENANCE_REPORT_RETIREMENT_2026-08-11.md) — O1 zero-consumer deletion account; retires the unregistered provenance-rate sampler while retaining the typed core audit and source-anchor witnesses
- [ACCIDENTAL_COMPLEXITY_O1_SEEDED_FAULT_STUDY_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_O1_SEEDED_FAULT_STUDY_ACCOUNT_2026-08-11.md) — descriptive O1 formal-frontier account; retains the observation-only seeded-fault falsifier with synthetic rail/outcome witnesses and an explicit real-corpus deletion blocker
- [ACCIDENTAL_COMPLEXITY_O1_REFERENCE_RECALL_AUDIT_ACCOUNT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_REFERENCE_RECALL_AUDIT_ACCOUNT_2026-08-12.md) — descriptive O1 measurement-frontier account; retains the FI gold/proxy reference-recall audit with upper-bound semantics and an explicit successor/deletion trigger
- [ACCIDENTAL_COMPLEXITY_O1_SE_BENCH_ADAPTER_ACCOUNT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_SE_BENCH_ADAPTER_ACCOUNT_2026-08-12.md) — descriptive O1 contract-frontier account; retains the statically cold SE comparator with exact status/residue/witness parity and an explicit canonical-successor trigger
- [ACCIDENTAL_COMPLEXITY_O1_RESOLUTION_MISS_ANALYZER_RETIREMENT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_RESOLUTION_MISS_ANALYZER_RETIREMENT_2026-08-12.md) — O1 zero-consumer deletion account; retires the unregistered FI resolution-miss analyzer while retaining registry, alias, and historical-bucket ownership
- [ACCIDENTAL_COMPLEXITY_O1_SPEC_LEDGER_CATALOG_RATCHET_ACCOUNT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_SPEC_LEDGER_CATALOG_RATCHET_ACCOUNT_2026-08-12.md) — O1 formal-artifact account; closes 18 discovered FI/NZ/SE/UK catalog gaps with typed hypotheses and FI role/falsifier metadata without granting replay authority
- [ACCIDENTAL_COMPLEXITY_O1_RETAINED_OFFLINE_OWNERS_ACCOUNT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_RETAINED_OFFLINE_OWNERS_ACCOUNT_2026-08-12.md) — O1 retained-owner account; bounds remaining offline audit, migration, coverage, confirmation, benchmark, fault, and spec-catalog surfaces with machine-enforced stop/bank/parity/deletion triggers
- [ACCIDENTAL_COMPLEXITY_O1_CACHE_LIFECYCLE_ACCOUNT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_CACHE_LIFECYCLE_ACCOUNT_2026-08-12.md) — O1 cache-rent account; inventories FI/NZ/API lifecycle and performance-artifact caches with explicit invalidation/parity gates and no unmeasured optimization claim
- [ACCIDENTAL_COMPLEXITY_O1_CROSS_FRONTEND_FORMAL_FRONTIERS_ACCOUNT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_O1_CROSS_FRONTEND_FORMAL_FRONTIERS_ACCOUNT_2026-08-12.md) — O1 cross-frontend account; bounds EE/EU/NZ/SE formal, acquisition, guard, replayability, attribution, and assumption frontiers with typed owners and deletion triggers
- [ACCIDENTAL_COMPLEXITY_PROGRAMME_FINAL_AUDIT_2026-08-12.md](ACCIDENTAL_COMPLEXITY_PROGRAMME_FINAL_AUDIT_2026-08-12.md) — descriptive programme-wide reconciliation; records current ledger counts, tranche/terminal-criterion status, qualification residuals, branch audit, and explicit next deletion/parity triggers without claiming completion
- [ACCIDENTAL_COMPLEXITY_F1_FI_WHOLE_SECTION_REPLACE_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F1_FI_WHOLE_SECTION_REPLACE_ACCOUNT_2026-08-11.md) — descriptive F1 reconnaissance; bounds the exact FI whole-section replacement population and records the typed-owner/compatibility-writer frontier without authorizing replay cutover
- [ACCIDENTAL_COMPLEXITY_F2_FI_SUBSECTION_REPLACE_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F2_FI_SUBSECTION_REPLACE_ACCOUNT_2026-08-11.md) — descriptive F2 reconnaissance; bounds ordinary FI whole-subsection replacement and keeps sparse, recovery, migration, temporal, and compatibility frontiers explicit
- [ACCIDENTAL_COMPLEXITY_F3_FI_ITEM_REPLACE_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F3_FI_ITEM_REPLACE_ACCOUNT_2026-08-11.md) — descriptive F3 reconnaissance; bounds ordinary FI item replacement and keeps subitem, intro, sparse, recovery, migration, and compatibility frontiers explicit
- [ACCIDENTAL_COMPLEXITY_F4_FI_SECTION_INSERT_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F4_FI_SECTION_INSERT_ACCOUNT_2026-08-11.md) — descriptive F4 reconnaissance; bounds ordinary FI whole-section insertion and keeps descendant, duplicate-label, temporary, migration, materialization, and compatibility frontiers explicit
- [ACCIDENTAL_COMPLEXITY_F5_FI_SECTION_REPEAL_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F5_FI_SECTION_REPEAL_ACCOUNT_2026-08-11.md) — descriptive F5 reconnaissance; bounds ordinary FI whole-section repeal and keeps tombstone, PIT, duplicate-label, temporal, descendant, and compatibility frontiers explicit
- [ACCIDENTAL_COMPLEXITY_F6_FI_RENUMBER_MOVE_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F6_FI_RENUMBER_MOVE_ACCOUNT_2026-08-11.md) — descriptive F6 reconnaissance; bounds ordinary FI relabel/move migration and keeps restructure, collision, temporal, source-group, and compatibility frontiers explicit
- [ACCIDENTAL_COMPLEXITY_F7_FI_HEADINGS_NAMED_ROWS_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F7_FI_HEADINGS_NAMED_ROWS_ACCOUNT_2026-08-11.md) — descriptive F7 reconnaissance; bounds typed FI heading/intro facets and named-row elaboration while retaining body, recovery, lowering, and execution-subject frontiers
- [ACCIDENTAL_COMPLEXITY_F8_FI_SPARSE_OMISSION_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F8_FI_SPARSE_OMISSION_ACCOUNT_2026-08-11.md) — descriptive F8 reconnaissance; bounds typed FI sparse-slot/completeness and omission recovery while retaining fallback, tail, apply, and projection frontiers
- [ACCIDENTAL_COMPLEXITY_F9_FI_COMMENCEMENT_TEMPORARY_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F9_FI_COMMENCEMENT_TEMPORARY_ACCOUNT_2026-08-11.md) — descriptive F9 reconnaissance; bounds typed FI commencement, deferred dates, temporary overlays, expiry windows, VTS accounting, and PIT absence while retaining temporal and compatibility frontiers
- [ACCIDENTAL_COMPLEXITY_F10_FI_CROSS_ACT_MANUAL_FRONTIER_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_F10_FI_CROSS_ACT_MANUAL_FRONTIER_ACCOUNT_2026-08-11.md) — descriptive F10 reconnaissance; bounds typed FI cross-act commencement residuals and final proof admission while retaining unresolved, legacy, and non-authorizing frontiers
- [ACCIDENTAL_COMPLEXITY_TCA_FI_WRITE_RECEIPT_BOUNDARY_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_TCA_FI_WRITE_RECEIPT_BOUNDARY_ACCOUNT_2026-08-11.md) — descriptive TCA reconnaissance; bounds FI/core write receipts, independent mutation-boundary and totality proofs, neutral transition accounting, and the no-authority owner split without a cross-plane cutover
- [ACCIDENTAL_COMPLEXITY_S1_FI_NAMESPACE_BOUNDARY_ACCOUNT_2026-08-11.md](ACCIDENTAL_COMPLEXITY_S1_FI_NAMESPACE_BOUNDARY_ACCOUNT_2026-08-11.md) — descriptive S1 reconnaissance; maps FI/core product and namespace owners, confirms typed XML/apply boundaries, and retains no-cutover/refactor parity frontiers

## Theory and Long-Term Design

- [THEORY_OF_LAWVM.md](THEORY_OF_LAWVM.md)
- [LAWVM_COMPILER_DIFFICULTY.md](LAWVM_COMPILER_DIFFICULTY.md)
- [PROOF_BOUNDARY.md](PROOF_BOUNDARY.md)
- [PROOF_ALGEBRA.md](PROOF_ALGEBRA.md)
- [PROOF_CLAIMS_ALGEBRA.md](PROOF_CLAIMS_ALGEBRA.md)
- [EVIDENCE_INFERENCE_MODEL.md](EVIDENCE_INFERENCE_MODEL.md)

## Current Implementation Maps

- [LAWVM_SEMANTIC_SPINE_STATUS.md](LAWVM_SEMANTIC_SPINE_STATUS.md) — **current
  descriptive implementation map**, authority: repository state only; owner:
  LawVM semantic architecture; review base `941023cf2`; successor: none. It is
  the maintained owner-by-owner account of serving, direct-family,
  observation, transitional, predecessor, and missing semantics. Update it in
  the same change as a semantic cutover; unmerged lanes and historical design
  notes do not change its status.

The semantic spine and each proposition's normative owner control when an
implementation plan or dated execution map uses an older identity, carrier,
materialization, or authority shape. Such plans remain useful implementation
evidence, but they neither override the maintained target nor establish that a
target is serving.

The six algebra-integration plans below form one coordinated program. Source
history and canonical-operation/account closure are foundations; finite
selection consumes their identities and exact contexts; authority/finality
consumes independently checked transition evidence; CNF and public claims are
non-authorizing consumers whose advanced atoms remain blocked until their proof
owners are production-live. Census, vector, and adversarial lanes can proceed
in parallel, but shared semantic owners retain one serialized writer.

- [SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md](SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md) —
  adjudicated, agent-executable plan of record for the six-plan dependency
  order, existing-owner reuse, independence/stability levels, bounded task
  packets, merge/review gates, and the conditional AF stop boundary. It
  authorizes reversible internal work only; public schema, durable identity,
  source policy, and authority decisions remain owner-gated.

- [SIX_ALGEBRA_UNBLOCK_EXECUTION_PLAN_2026-08-12.md](SIX_ALGEBRA_UNBLOCK_EXECUTION_PLAN_2026-08-12.md) —
  live-repository unblock supplement selecting the conditional two-member FI
  `2026/87` operation vertical, pinning its contextual-anchor/source-history/
  candidate/apply prerequisites, retaining the `2022/526` subset stop, and
  providing exact Luna/Sol dispatch, test, commit, and deletion gates.

- [SIX_ALGEBRA_REMAINING_IMPLEMENTATION_PLAN_2026-08-12.md](SIX_ALGEBRA_REMAINING_IMPLEMENTATION_PLAN_2026-08-12.md) —
  adjudicated execution overlay after the bounded FI operation vertical, FS0,
  CNF0, public-claim foundations, and STORE0; records the exact bounded
  qualification, separates the legacy A3 and dossier propositions, and gives
  dependency-ordered owner, falsifier, stop/bank, agent, test, commit, and
  active-branch integration gates for every remaining or blocked lane.

- [FI_A3_LEGACY_CONSUMER_IDENTITY_INVENTORY_2026-08-12.md](FI_A3_LEGACY_CONSUMER_IDENTITY_INVENTORY_2026-08-12.md) —
  R1 pinned inventory and freeze artifact for legacy FI source-group consumers,
  IDs, snapshots, migration/deletion triggers, and the explicit
  no-production-relation-consumer result.

- [FI_S2_MEMBER_SLOT_SCOPE_OWNER_AUDIT_2026-08-12.md](FI_S2_MEMBER_SLOT_SCOPE_OWNER_AUDIT_2026-08-12.md) —
  historical: archive-backed, observation-only 2022/526→2021/978 source/canonical
  member, sparse-slot, scope, and total-accounting packet; its production
  builder is deleted.

- [FI_R4A_SELECTION_OWNER_FIT_AUDIT_2026-08-12.md](FI_R4A_SELECTION_OWNER_FIT_AUDIT_2026-08-12.md) —
  real four-cell finite-selection census for 2023/127 sections 3/4 around
  2026-01-26; typed temporal boundary observed, population/version owner
  missing, and no selection authority minted.

- [FI_R5A_CNF_OWNER_FIT_AUDIT_2026-08-12.md](FI_R5A_CNF_OWNER_FIT_AUDIT_2026-08-12.md) —
  CNF owner-fit matrix for the bounded structure/text profile; existing core
  carriers fit, while selected-state/address/identity/occupancy ownership
  remains upstream and no FI-local CNF carrier is justified.

- [FI_A5_A6_BOUNDED_PROFILE_SUPPORT_MANIFEST_2026-08-12.md](FI_A5_A6_BOUNDED_PROFILE_SUPPORT_MANIFEST_2026-08-12.md) —
  R0 roots, anchors, bounded test matrix, and explicit archive-recheck
  availability/qualification limits for the evidence-only FI 2026/87 pair.

- [STORE0_SEMANTIC_STREAM_BOUNDARY_ADR_2026-08-12.md](STORE0_SEMANTIC_STREAM_BOUNDARY_ADR_2026-08-12.md) —
  landed documentation decision; inventories immutable stage, source, claim,
  provenance, API/SQLite, and performance stores; records the reviewed SM1 NZ
  manifestation-history and GB5 FI verification-observation consumers; and
  defines the CAS/crash/reopen/idempotency requirements; bounded opaque-store
  mechanics are landed, while domain migration and authority remain closed.
- [FI_R6B_ARCHIVE_HISTORY_CENSUS_2026-08-12.md](FI_R6B_ARCHIVE_HISTORY_CENSUS_2026-08-12.md) —
  archive-backed FI source-history census; records the available source spans
  and explicitly leaves keeper/current head and revision history uncomputed.
- [HISTORICAL_CHECKED_TRANSITION_E1_DECISION_2026-08-12.md](HISTORICAL_CHECKED_TRANSITION_E1_DECISION_2026-08-12.md) —
  public-claim transition decision; banks the no-named-consumer result without
  introducing a public atom or transition authority.
- [STORE_R8A_TWO_CONSUMER_REQUIREMENTS_2026-08-12.md](STORE_R8A_TWO_CONSUMER_REQUIREMENTS_2026-08-12.md) —
  superseded two-real-consumer requirement packet; its manual-claim/NZ wording
  is retained as design history, while STORE0 now records SM1 NZ source-history
  and GB5 FI verification-observation consumers as the reviewed pair.
- [UK_R9A_PRODUCTION_OPERATION_WITNESS_CENSUS_2026-08-12.md](UK_R9A_PRODUCTION_OPERATION_WITNESS_CENSUS_2026-08-12.md) —
  archive-backed UK landed/no-write witness census; source/effect-to-actual
  operation ownership remains blocked and no R9b adapter is authorized.

- [CANONICAL_OPERATION_CALCULUS_INTEGRATION_PLAN.md](CANONICAL_OPERATION_CALCULUS_INTEGRATION_PLAN.md) —
  proposed, non-normative convergence plan for closed operations, intrinsic
  effect/occurrence identity, total outcomes, footprints, groups, transition
  accounts, staged family migration, independent checking, and delegation
- [SOURCE_MANIFESTATION_CORRECTION_INTEGRATION_PLAN.md](SOURCE_MANIFESTATION_CORRECTION_INTEGRATION_PLAN.md) —
  proposed, non-normative plan for append-only source history, stable source-unit
  revisions, correction events, total deltas, policy selection, currentness,
  revalidation, identity crosswalks, and delegation
- [FINITE_SELECTION_ALGEBRA_INTEGRATION_PLAN.md](FINITE_SELECTION_ALGEBRA_INTEGRATION_PLAN.md) —
  proposed, non-normative evolution plan for finite candidate universes,
  total cell decisions, proof-carrying blockers, temporal/source/account binding,
  root commitments, staged qualification, and delegation
- [AUTHORITY_FINALITY_ALGEBRA_INTEGRATION_PLAN.md](AUTHORITY_FINALITY_ALGEBRA_INTEGRATION_PLAN.md) —
  proposed, non-normative high-regret plan for verifier-owned admission,
  independent transition accounts, exact-state authority, atomic commit,
  durable namespace heads, leases/currentness, recovery, and delegation
- [PUBLIC_CLAIM_ALGEBRA_INTEGRATION_PLAN.md](PUBLIC_CLAIM_ALGEBRA_INTEGRATION_PLAN.md) —
  proposed, non-normative plan separating claim declarations, evaluated results,
  exact proof context, lifecycle/currentness, dependency invalidation, public
  stability, compatibility, and delegation; its 2026-08-11 evidence records the
  real projection-consumer descriptor audit without schema freeze
- [CANONICAL_NORMATIVE_FORM_INTEGRATION_PLAN.md](CANONICAL_NORMATIVE_FORM_INTEGRATION_PLAN.md) —
  proposed, non-normative plan for a profile-indexed, total, read-only legal-state
  projection, intrinsic identity, transformation accounts, unsafe distinctions,
  operation congruence, cross-frontend qualification, and delegation; public-claim
  schema-owner blockers remain explicit and non-authorizing

The 2026-08-11 implementation wave deliberately stops at evidence/read-only
owners: source history, canonical-operation outcomes, finite-selection
adaptation/checking, public-claim evaluation/lifecycle, and a conservative CNF
projection are present.  FI-FI dossier totality now has a production closure
gate, and selected-state CNF qualification now has a real FI owner-join
blocker; neither silently upgrades an incomplete population.  Authority/
finality remains an explicitly unsupported shadow comparator with a
rejection-only apply bridge.  No public schema freeze, portable permit,
durable store, lease, finality, or current-reliance claim is introduced by
this wave.

Latest qualification evidence for the wave is intentionally recorded here so
the plan status is not inferred from file presence alone: the Sweden/SFS
source-history crosswalk now runs the independently supplied source-account
expected-universe checker (including tampered-event rejection); the bounded
production source-history adapter now composes that path's exact policy,
selection head, availability, historical checkability, optional currentness,
and dependency invalidation plans without granting replay authority; FI and NZ
retain explicit missing-owner guards where those owner facts are absent; the
Sweden second-frontend report and its real production-path test retain exact
finite-selection, CNF identity/occupancy/account-head, and public
claim/lifecycle/schema-owner blockers. The bounded UK second-frontend report
and real archive-fixture test consume only typed `UKEffectRecord` source-row
evidence; they retain exact finite/CNF/public owner blockers because
`uk_candidates.py`/`CandidateSetCoverage` are frontier projections, not an
independent applicability universe or selected-state/account owner. The
source and finite-selection
qualification shard passes; the production operation-account
observation checker and immutable-IR CNF adapter suites pass; the operation,
selection, source, and authority foundation suites pass; the CNF/public suites
pass with projection-only semantics; plan-scoped Ruff and Ty checks are clean;
the shard ownership validator passes; and the Finland replay-rules shard
passes after the execution-subject read-set bump. The focused FI pilot and
replay/source-adjudication suites now pass their 162- and 443-test runs,
respectively, with only their declared skips/xfails.
The finite-selection checker also verifies that an externally supplied expected
index covers the dataset's declared typed cell domain; an omitted cell emits
`FINITE_SELECTION.DECLARED_CELL_DOMAIN_MISMATCH` rather than passing on copied
metadata roots. The production-seam regression is
`test_checker_rejects_expected_population_that_omits_declared_cell`; this is a
read-only accounting guard and does not create a candidate universe or grant
selection/replay authority.
The bounded NZ second-family source-version crosswalk also passes its focused
typed fixture: it retains the local `act_public_1957_87` metadata anchor,
`NZSourceDocument` history witnesses, and `NZVersionDiff` changes while
reporting `BLOCKED_MISSING_OWNER` for substrate manifestation/unit-revision,
raw-witness, total-delta, correction-event, expected-universe/account,
source-policy, and account-head-currentness owners. No committed NZ
XML/farchive bytes are available in this worktree, so this is a
source/evidence report only; it does not qualify a source account, assert
authenticity or currentness, or grant replay authority.
The FI finite-universe audit's production-path result is deliberately a
typed owner gap: `process_muutoslaki` owns only the one bounded
`compiler_emitted_interpretations` account, not an independently enumerated
finite question-surface cell domain. Its `NOT_COMPUTED` report retains a
distinct `finite_question_surface_cell_domain` commitment alongside the
candidate-account commitments; no candidate, scope, identity, currentness,
selection, or replay authority is inferred from the producer's selected
claim/status. The operation family matrix now drives the real apply seam for qualified
whole-node replace/insert/repeal and retains renumber/move/heading/text-patch/
meta as typed blockers; the FI candidate-universe audit drives the real
``process_muutoslaki`` path and records its missing external owner
commitments; and the real FI CNF replay dossier crosses into public-claim
evaluation only as an exact-context blocker/``NOT_COMPUTED`` result. The
read-only dossier is also exposed from ``ReplayResult.cnf_replay_dossier``;
the source/selection hardening pass replaced load-bearing dynamic attribute
fallbacks with closed typed dispatch in the new account adapters.
The bounded CNF owner-frontier join
(``core/cnf_owner_frontier.py``) now runs against the FI dossier and the UK
immutable replay-state fold. Its typed report keeps intrinsic
entity/incarnation identity, occupancy/tombstone, selected-state-root, and
history/source/transition account-head owners separate. FI migration-ledger
and address-keyed timeline rows, and UK replay mutation/migration/timeline
side-channels, remain evidence-only; labels, eId/id, position, and text never
become identity. The focused guard is
``tests/test_cnf_owner_frontier.py``. Both frontend paths remain blocked until
their owners supply a complete binding and exact context; no root or public
schema is guessed.
The bounded FI actual-operation report
``finland.operation_account_qualification.qualify_fi_operation_accounts`` now
feeds applied closed-occurrence rows (typed operation, immutable before/after
IR snapshots, and landed receipt) to the independent operation checker and
retains a root-bound crosswalk to the production FI terminal-outcome report.
Its real production-path fixture remains blocked by the typed
``IDENTITY_UNRESOLVED`` residual because the FI source anchor is absent; the
report preserves that gap and does not invent identity, account facts, or
no-op/outcome authority. Non-landed rows distinguish an outcome-owner gap,
blocked outcome witness, and the still-missing independent account-facts
owner. UK ``UKEffectRecord`` rows and NZ ``NZSourceDocument``/
``NZVersionDiff`` rows remain source/effect or source-version evidence only:
both lack an independently owned actual before/after state plus receipt/audit
account, so their actual-operation rows remain explicitly blocked.
The CO7 owner-frontier audit deliberately adds no aggregate carrier: it would
restate evidence without supplying an independent owner. The exact blockers
are now recorded as a stop condition in the CO plan: FI needs stable
source-unit/occurrence identity, independent non-landed account facts, and
full family coverage; UK and NZ each need canonical operation binding, an
independently supplied before/after state pair, a receipt/audit relation, and
a total applied/no-op/rejected outcome owner. Until one frontend supplies all
four facts from an independent source path, the existing FI checker residual
and UK/NZ source/effect reports remain the qualification surface. No address,
label, position, XML path, oracle row, operation id, or report status may be
used to fill that gap.
The CO5 dependency evidence owner now retains exact closed-operation
group/conflict rows and typed predecessor-binding blockers through the real FI
``FiPromotionApplyBatchClosed.dependency_evidence`` property; its production
test preserves sequential/partial landing and asserts
``atomic_commit_proved=False``. FI predecessor occurrence IDs and the closed
subject descriptor remain explicit qualification blockers rather than inferred
from apply order, and no replay/authority/public schema surface changed.
An offline source/wheel build and release hygiene also succeed under an
explicit writable temporary directory and offline package cache.  The final
all-affected invocation is not a whole-tree green run: the latest sandbox run
stops first in the unrelated Norway no-bench adapter because its forkserver
cannot bind a Unix socket (``PermissionError: Operation not permitted``); a
separate prior run reached the unrelated Estonian archive's
schema-0-versus-schema-3 mismatch in the local fixture.  Separate direct FI
shards may still expose corpus-specific
regex-timing or source-group residual-census findings; none is being hidden as
algebra qualification.  The remaining qualification frontier is real
selected-state-to-CNF wiring, independent actual-operation account
reconstruction (with INSERT/REPEAL parent/child-list receipt projection now
owned by a named observation rule), FI/second-frontend multi-version/source-family evidence,
and public schema/consumer ratification.  FI-FI dossier qualification is
positive only for a complete typed dossier universe; the real corpus still
retains source-footing and unresolved-cause blockers.  AF3--AF6 remain blocked
by the explicit owner/store prerequisites in the authority plan.

Execution protocol for the remaining work: use bounded Luna-max lanes for
independent implementation, fixtures, and qualification work on a pinned base;
serialize merges at shared semantic owners and their dependants.  Reserve a
Sol lane for a genuinely hard reliance/authority adjudication (as with the
AF3--AF6 stop boundary); it may review and block, but does not create an
authority-bearing implementation.  Close/interrupt superseded lanes before
starting a new wave.
- [BILINGUAL_EXPRESSION_REVIEW_SURFACE_PLAN.md](BILINGUAL_EXPRESSION_REVIEW_SURFACE_PLAN.md) —
  proposed, non-normative plan for the LawVM Explorer parallel-expression review surface:
  existing checker ownership, typed invariant findings, neutral FI/SV UX, total accounting,
  shared-row geometry, export/API boundaries, performance, testing, staged rollout, and the
  incorporated 2026-08-10 Pro review with remaining owner adjudications
- [CURRENT_STATE_2026-07-30.md](CURRENT_STATE_2026-07-30.md) — exact-head
  evidence snapshot: gates, FI benchmark/parser/scope census, CTSF, substrate,
  corpus hashes, and ranked action frontier
- [LAWVM_ARCHITECTURE_INDEX.md](LAWVM_ARCHITECTURE_INDEX.md)
- [LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md](LAWVM_A_PRIORI_HARD_QUESTION_REGISTER.md) —
  architecture-first closure register: generalized decisions across all planes/phases/waists,
  bounded empirical/external frontiers, and the domain-by-domain hardest-question sweep
- [LAWVM_STACK_MAP.md](LAWVM_STACK_MAP.md)
- [REGEX_TO_GRAMMAR_MIGRATION.md](REGEX_TO_GRAMMAR_MIGRATION.md) — when string matching stays regex (lint + prefilter) vs becomes a named recognizer/spec; applies AGENTS.md §1.11/§1.12 (regex/recognizer firewall) + §2.4
- [ARCHITECTURE_LEAK_LEDGER.md](ARCHITECTURE_LEAK_LEDGER.md) — EV-ranked backlog of representation/typing/authority leaks vs `LAWVM_PIPELINE_CONTRACT.md` (audit-and-enforce, not rewrite); 41 ranked sites + 2 CI-gate specs + 2 seam candidates from the e2e architecture-coherence audit

## Unavailable historical references

Older internal indexes named the following files, but they are absent from this source tree. They
are neither implicit contracts nor evidence that the described capability exists. Restore a file
deliberately with its current kind/status, or replace the reference with a live contract; do not
cite the missing name as authority.

- `COMPILER_OBSERVATION_STREAM.md`
- `FRONTEND_CAPABILITY_MATRIX.md`
- `MANUAL_COMPILATION_CLAIMS.md`
- `LEGAL_BRANCH_AND_AUTHORITY_AXIS.md`
- `FINLAND_ELABORATION_RULES.md`
- `FI_REFERENCE_CATALOGUE.md`
- `FINLAND_PERIODIC_TABLE.md`
- `LEGAL_SURFACE_GRAPH.md`
- `ESTONIA_FRONTEND_LIVING_SPEC.md`
- `ESTONIA_GUARD_LIVENESS_DISCIPLINE.md`
- `UK_REPLAY_LIVING_SPEC.md`
- `UK_OFFICIAL_DRAFTING_SOURCE_LEDGER.md`
- `US_LAWVM_STATUS.md`
- `SWEDEN_LAWVM_STATUS.md`
- `NEW_ZEALAND_LAWVM_STATUS.md`
- `NORWAY_LAWVM_STATUS.md`
- `OPEN_LAW_REGIME.md`
- `CONDITIONAL_ENACTMENT_AND_TEMPORAL_EFFECTS.md`
- `IMPLEMENTATION_DIVERGENCE_LEDGER.md`
- `LAWVM_INVARIANT_GENERATOR_V0.md`
- `INVARIANT_DISCIPLINE_AND_PRECEDENT.md`
- `LAWVM_AUDIT_INVARIANT_REGISTRY.md`
- `FINLAND_COVERAGE_GAP_REPORT.md`
