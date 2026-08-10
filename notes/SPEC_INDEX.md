> **Status (2026-07-15):** Current. Normative map + descriptive inventory. Active entries
> below resolve in this tree. Names inherited from older internal indexes whose files are absent
> are isolated in “Unavailable historical references” and carry no authority.

# LawVM Spec Index

Status: current public/spec index for the v0.1 release line.
Kind: normative map plus compact descriptive inventory.

This file points to the documents that should be treated as current for the
public v0.1 release line. Historical internal work queues and investigation
packets are not part of the public source tree.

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
- [LAWVM_PIPELINE_CONTRACT.md](LAWVM_PIPELINE_CONTRACT.md) — the checkable constitution of the pipeline: the central invariant + four sub-invariants (no silent drop/guess/authority-promotion/representation-regression), the 10 waists with canonical input/output/coverage/authority types, the six type-distinct planes, the no-reach-back rule + witness exception, closed conservation vocabularies, guard-liveness as a registry rule, the authority firewall in types, identity discipline, certificate as destination. Backlog measured against it: `ARCHITECTURE_LEAK_LEDGER.md`
- [CANONICAL_OP_SEMANTICS.md](CANONICAL_OP_SEMANTICS.md)
- [LAWVM_PROOF_SURFACES.md](LAWVM_PROOF_SURFACES.md)
- [REPLAY_INVARIANTS_AND_FAILURE_MODEL.md](REPLAY_INVARIANTS_AND_FAILURE_MODEL.md)
- [CONFORMANCE_CORPUS.md](CONFORMANCE_CORPUS.md)
- [SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md](SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md)
- [CROSS_JURISDICTION_ARCHITECTURE.md](CROSS_JURISDICTION_ARCHITECTURE.md)
- [SEAM_SPEC_PROVISION_STATE.md](SEAM_SPEC_PROVISION_STATE.md)
- [CERTIFICATE_SCHEMA_V0.md](CERTIFICATE_SCHEMA_V0.md) — temporal-dossier certificate, hash hierarchy, residue honesty, checker v0 contract
- CERTIFIED_TREE_TRANSITION_TRACE_V0.md — replayable transition grammar: base tree, content blobs, action semantics, state-root/checkpoint semantics
- [APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md](APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md) — the semantic apply waist: ScopedTargetResolver/ResolverBinding, fallback rungs, WriteReceipt, ObservedWriteAudit, occupancy contract, transition-leaf production
- [PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md](PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md) —
  normative contract separating non-granting assessment, neutral account/validation/
  reconstruction, isolated dry-run/adjudication evidence, and exact-head process-local admission
- [IDENTITY_TEMPORAL_ALGEBRA.md](IDENTITY_TEMPORAL_ALGEBRA.md) — normative target for intrinsic
  entity/incarnation/version identity, time-varying address assignments, lifecycle/lineage events,
  contingent time, same-moment conflicts, PIT materialization, and schema crosswalks
- [PUBLIC_SCHEMA_PLANE_REGISTRY.md](PUBLIC_SCHEMA_PLANE_REGISTRY.md) — normative target requiring
  every public schema to declare one plane, authority semantics, canonical roots, coverage,
  rebuild/import behavior, compatibility, sensitivity, and deterministic ownership
- [DISCIPLINE_GATES.md](DISCIPLINE_GATES.md) — normative (cited by AGENTS.md §4)
- [UNIFIED_BENCH_CONTRACT.md](UNIFIED_BENCH_CONTRACT.md) — normative (cited by AGENTS.md §4)
- [FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md](FI_JOHTOLAUSE_SURFACE_PARSER_CONTRACT.md) — normative (cited by AGENTS.md §4)

## Finland Reference Frontend

- [FINLAND_FRONTEND_ELABORATION_ARCHITECTURE.md](FINLAND_FRONTEND_ELABORATION_ARCHITECTURE.md)
- [FINLAND_CLAUSE_AST_SPEC.md](FINLAND_CLAUSE_AST_SPEC.md)
- [FINLAND_PAYLOAD_IR_SPEC.md](FINLAND_PAYLOAD_IR_SPEC.md)
- [FINLAND_XML_INGEST_ONLY_SOURCE_MODEL.md](FINLAND_XML_INGEST_ONLY_SOURCE_MODEL.md)
- [FINLAND_ELABORATED_GROUP_SPEC.md](FINLAND_ELABORATED_GROUP_SPEC.md)
- [FINLAND_SPARSE_SUBSECTION_SLOT_SPEC.md](FINLAND_SPARSE_SUBSECTION_SLOT_SPEC.md)
- [FI_AMENDMENT_DRAFTING_GRAMMAR.md](FI_AMENDMENT_DRAFTING_GRAMMAR.md) — best-practice johtolause drafting guide derived from the per-rule register tiers (32 canonical / 7 accepted / 22 discouraged / 5 archaic)

## Other Frontends

- [FRONTEND_MATURITY_BY_WAIST.md](FRONTEND_MATURITY_BY_WAIST.md) — conservative
  cross-jurisdiction implementation account by typed waist, with explicit controlling limitations
  and the hardest next boundary for every frontend/domain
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

## Theory and Long-Term Design

- [THEORY_OF_LAWVM.md](THEORY_OF_LAWVM.md)
- [LAWVM_COMPILER_DIFFICULTY.md](LAWVM_COMPILER_DIFFICULTY.md)
- [PROOF_BOUNDARY.md](PROOF_BOUNDARY.md)
- [PROOF_ALGEBRA.md](PROOF_ALGEBRA.md)
- [PROOF_CLAIMS_ALGEBRA.md](PROOF_CLAIMS_ALGEBRA.md)
- [EVIDENCE_INFERENCE_MODEL.md](EVIDENCE_INFERENCE_MODEL.md)

## Current Implementation Maps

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
- [ARCHITECTURE_LEAK_LEDGER.md](ARCHITECTURE_LEAK_LEDGER.md) — EV-ranked backlog of representation/typing/authority leaks vs `LAWVM_PIPELINE_CONTRACT.md` (audit-and-enforce, not rewrite); 27 ranked sites + 2 CI-gate specs + 2 seam candidates from the e2e architecture-coherence audit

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
