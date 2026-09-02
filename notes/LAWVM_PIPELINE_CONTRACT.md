> **Status (2026-08-24):** Current. Kind: Normative (the canonical vocabulary
> owner for pipeline terms). Backlog measured against it lives in
> `ARCHITECTURE_LEAK_LEDGER.md`. The detailed proposition/owner handoffs are
> owned by `LAWVM_SEMANTIC_SPINE.md`.

# LAWVM_PIPELINE_CONTRACT.md

> Normative. This is the constitution of the LawVM pipeline. It is checkable, not aspirational.
> Cross-frontend: FI/UK/US/NZ/EE all inherit this contract; the core types named below are jurisdiction-neutral.

## 0. Doctrine (one page)

LawVM is a deterministic, proof-carrying compiler for legal text-state. It transforms official source bundles into typed temporal text-state through a sequence of narrow **waists**. Each waist has a canonical input proposition, a nominal closed outcome, and a proposition-specific complete account. Source/provenance witnesses, typed residuals, coverage, and assessments live in the exact account types that own them. These facts do not share one universal result carrier or authority surface.

Stages are **forward-only**: a later stage MAY cite earlier/lower representations as evidence, but MAY NOT re-derive semantic authority from a lossier representation after a typed owner exists.

Every transform is **total in the accounting sense**: input material is accepted, rejected, residualized, or marked benign — never silently dropped.

The six planes (source, surface, legal-state, evidence, projection, overlay — enumerated in §3) are **type-distinct**. Authority is not a plane but a firewall surface carried across them (§7). Evidence and overlays do not authorize replay. Crossing into legal-state mutation requires typed validation plus exact-subject, exact-state phase-local admission.

All public outputs are **projections from exact checked or explicitly
uncheckable proposition computations and their retained accounts**. A certificate or
dossier is one possible product, not the universal spine. Clean claims are
forbidden when scoped blocking residue exists. The checker contract — not the
generator's confidence — is the public trust boundary.

**The engineering aim is to make silent divergence a type error and every remaining unknown a first-class object.**

## 1. The central invariant

> No stage may silently convert uncertainty, incompleteness, source pathology, projection drift, or external assertion into legal-state authority.

This splits into four sub-invariants. A violation of any is a defect, ranked by whether it is **witnessed** (recorded as a typed Finding/Residual reachable from a public surface) or **silent** (no such record). Silent violations rank highest.

1. **No silent drop.** Every input unit/token/candidate/op/row is accepted, rejected-with-reason, residualized, or marked benign.
2. **No silent guess.** Any heuristic/positional/fallback decision emits a typed Finding or Residual carrying its rationale.
3. **No silent authority promotion.** No stage derives mutation permission from an `effect_execution_authorization` or `ExecutionAuthorization` flag alone, nor from evidence or outcome flags. Mutation requires an owning named phase-local validation/admission gate over the exact operation subject and state head; that validated gate may project its result into an `ExecutionAuthorization` compatibility carrier.
4. **No silent representation regression.** See §4.

## 2. The waist list (canonical input/output types)

Each waist MUST expose one exact proposition computation: a nominal closed
outcome plus the proposition-specific account that owns evidence, residuals,
findings, coverage, and assessments. The common claim/producer/check/seal/reuse
lifecycle is specified in [LAWVM_SEMANTIC_SPINE.md](LAWVM_SEMANTIC_SPINE.md)
§3 and [LAWVM_COMPUTATION_LIFECYCLE.md](LAWVM_COMPUTATION_LIFECYCLE.md). It
deliberately does not require every account to flatten into the current
`StageResult` fields.

For any reused or incrementally reconstructed computation, the stage-owned
dependency, freshness, qualification, invalidation, and population-accounting
law is [LAWVM_DEPENDENCY_CLOSURE.md](LAWVM_DEPENDENCY_CLOSURE.md). A lookup hit
or intact retained artifact is never a substitute for that current account.

The table is the coarse ten-waist pipeline view. The semantic spine refines the
source-to-legal handoff into candidate-neutral compiler-source requirements,
checkpointed candidate selection, exact selected-source reads,
source-compilation plan, exact base origin,
source-unit compilation, whole-work program, effective-time plan, binding,
admission, transition, state/lineage, timeline output/freeze, and
materialization owners.

The bounded current raw timeline-output/freeze proposition is owned by
[LAWVM_TIMELINE_OUTPUT_CONTRACT.md](LAWVM_TIMELINE_OUTPUT_CONTRACT.md). It
covers the ops-first compile product and its positive-verification boundary;
states-first UK ingestion and scheduler-derived runtime maps remain outside
that proposition.

| Waist | Canonical input type | Canonical output type | Coverage cert | Authority |
|---|---|---|---|---|
| source_identity | exact compilation claim + candidate-neutral compiler-source requirements + checkpointed source-account revisions/universe (TODAY: separate substrate source/source-history/source-use lineages and legacy sid/bytes paths coexist) | immutable selected compiler-source set and exact selected-source reads, or typed frontier, with complete requirement/candidate/group/read accounts | every required use and group, every admitted candidate, and every selected-source read has exactly one terminal | source/evidence only, non-executable; parsing, replay, oracle agreement, and read failure cannot select or substitute a source |
| token_structure | SourceWitness/SourceUnit (TODAY: bare `str` / `lxml._Element`) | ONE TokenTape (TODAY: 4 rival token types + IRNode) | TokenPartitionCertificate | source_witness, non-replay |
| surface_syntax | (SurfaceGraphSubject, source_units, body) + TokenTape | SourceSyntaxGraph → LegalSurfaceGraph | SyntaxCoverage (4-class union partition) | surface_only=True (firewalled, RAISES) |
| surface_families | SourceSurfaceBundle (TODAY public entry is `bytes`+`str`) | LegalSurfaceGraph (closed NODE/EDGE_KINDS) | TokenPartitionCertificate + certify_graph_coverage | surface_only=True (firewalled) |
| canonical_op | immutable selected compiler-source set + exact selected-source reads + resolved typed base/amendment source clauses/members | frontend source-compilation plan + checked enactment-genesis/imported-snapshot base origin + nominal amendment/standalone source-unit outcomes/accounts + checked whole-work compiled program containing CompiledOperationOccurrences or typed member terminals (TODAY: compatibility base trees/ops, source-order replay state, and broad side-stream carriers remain outside one canonical program rail) | exact selected-read, base source/compartment/occurrence, amendment source-unit, formula/member, and program-output populations with total crosswalks | source/surface-derived program; source gap is not legal absence, source order is not legal order, and no value is mutation authority |
| apply_receipt | plan-bound attempt + exact prestate + exact binding + phase-local admission (TODAY: most families still enter through compatibility `ResolvedOp`/apply requests) | CheckedTransitionOutcome + WriteReceipt + ObservedWriteAudit + transition account | complete attempt terminals + MutationBoundaryProof | admission exists only for the exact in-process attempt; no portable capability (TODAY: the exact fresh-admission path is bounded to a Finland direct family and retains transitional dry-run/account state) |
| timeline_materialization | checked positive and negative/base/event producer populations, then exact frozen history subject + closed legal-PIT request | frozen timeline/index account, then total selected-state cut + completed/withheld/unavailable materialization result + derivation account (TODAY: the serving materializer still combines selection with rekey, query-time absence admission, sparse-content inference, topology recovery, and publication projection) | producer/output/placement bijection + one disposition per positive/negative candidate occurrence + one outcome per relevant locus + total snapshot-relation/assembly accounting | legal-state plane; checked negative occurrences come from transition-owned state, never null-content inference; no source/operation reach-back; incomplete cuts never occupy the completed legal-value slot |
| certificate | exact nominal proposition computation + fixed CheckProfile + checker outcomes (TODAY: the concrete certificate builder consumes compatibility stage and identity surfaces) | SealEvaluation + optional assurance seal + separately justified retained artifact; certificate schemas are product-specific | one outcome per required checker + proposition-specific coverage | checking/sealing/retention/reuse are non-authorizing; outward claim and mutation admission are separate |
| projection | LegalSurfaceGraph / SourceSyntaxGraph | rows + projection_root + projection_coverage + verifier_status (TODAY: `dict[str,Any]` rows) | UnionOwnershipResult (standalone, not attached) | surface_only; truthy author-set authority fields are rejected |
| overlay | ProvenanceAssertion / FetchedSource / surface `str` | AuthorizationResult / ExecutionAuthorization (non-granting projection) / MorphCandidate / RegistryResult | per-item status (no waist aggregate) | non-granting, composer-derived evidence only |

The detailed compiler-source-selection boundary is
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).
The canonical-op aggregation boundary is
[LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md).
Its exact base-source/genesis/import subowner is
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md).
The legal-history planning boundary is
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md),
and the exact mutation boundary is
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md).
The legal-negative-state subowner is
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md):
the first product is a frontend-local address-locus consequence for one exact
permanent-repeal family; identity closure and shared Core promotion remain
separately gated.
The legal-topology subowner is
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md): source,
legal, and publication parentage remain distinct; an ordered legal locus
forest is state; action-specific topology consequences commit atomically; and
materialization consumes topology without source/fold/oracle reach-back.
Source selection, base origin, compiler order, legal effective-time planning,
and exact-prestate binding remain five different propositions; no compatibility
orchestrator may collapse their identities or authority.

## 3. The six planes — one-line rule each

- **A. Source plane** — *Source identity is evidence footing, not semantic truth.* Owns bytes, locators, normalization, spans, bundle hash.
- **B. Surface/syntax plane** — *Surface facts are not replay authority.* Owns tokens, structure, references, definitions, temporal/modal/condition surfaces, surface residuals.
- **C. Legal-state plane** — *Only an exact compiled-and-bound attempt admitted at the process-local gate may mutate legal state.* Owns canonical ops, bindings, temporal events, replay fold, timelines, materialized text-state.
- **D. Evidence/proof plane** — *Evidence explains authority; it does not become authority by existing.* Owns witnesses, findings, proofs, frontiers, residual ledgers, candidate sets, mutation-boundary proofs, pathologies.
- **E. Projection plane** — *Projection is not the source of truth; it must be derivable from a committed proposition computation/account or product-specific dossier.* Owns seam/dump/viewer/parquet/SQLite/packet rows.
- **F. Overlay/enrichment plane** — *Providers may help LawVM see more; they may not become the reason LawVM claims to know.* Owns external assertions, LLM proposals, morphology, human review, manual claims, registry enrichments.

## 4. The no-representation-regression rule (with the witness exception)

```
Raw text MAY be evidence.
Raw text MAY be input to an owning parser.
Raw text MAY NOT be a semantic escape hatch.
```

ALLOWED: a stage carries raw/source spans + surface_text as witnesses (e.g. ReferenceExpr.source_span); a stage feeds raw text into the ONE owning parser for that family; lexical tokenization / closed-class marker detection / sound prefilters / local-format parse / diagnostic rendering.

FORBIDDEN: after a typed upstream object already owns a phenomenon, a later stage re-parses raw/source/rendered/oracle text to (a) invent or drop a LegalOperation, (b) derive a legal-state lifecycle decision, or (c) reconstruct semantic identity — without carrying a blocking-or-witnessed Finding for the parser-miss.

**The witness exception, operationalized:** a raw-text reach-back is tolerable ONLY IF it stamps a `witness_rule_id` on every produced/dropped object AND emits a typed Finding/Residual reachable from a public surface. The canonical positive example is `uncovered_kumotaan_recovery` (witnessed). The canonical violation is `kumotaan_replay._inject_pure_kumotaan_repeal_ops` (identical re-parse, no witness).

## 5. Totality / conservation enums (closed vocabularies)

Every accounting object MUST classify into one of these closed sets — `is_partition()` (buckets sum to total) is the checkable form; an empty/unknown bucket forces a BLOCKED status, never silent.

- **Token/source span:** `owned_by_parser | benign_uninterpreted | typed_residual | unowned_violation` (unowned_violation MUST → 0; `is_clean()` asserts it).
- **Candidate effect:** `executable | blocked_candidate | manual_frontier | source_pathology | oracle_pathology | out_of_scope`.
- **Reference:** `resolved | statute_only | ambiguous | open | broken | unsupported`.
- **Certificate row:** `confirmed | qualified | blocked | not_applicable | invalid_if_unknown_in_clean_certificate`.
- **Apply disposition:** `APPLIED | APPLY_FAILED | NO_APPLY_PASS`; observed-write status `clean | qualified | violation`.

**Governing principle: Completion = accounting + evidence, not silence.**

## 6. Guard-liveness as a constitutional registry rule

A check does not exist unless it can fire from production.

```
registered_blocking_finding_code
  REQUIRES fire_drill_test_id      # real pipeline input → production builder → production sink → public finding
  REQUIRES production_path          # reachable from the live compile/replay lane, not only a unit-internal call
  REQUIRES expected_surface         # verdict / projection / certificate
```

Enforcement: every code in `FINDING_REGISTRY` with `default_enforcement in {hard_fail, ...blocking}` MUST appear in `FIRE_DRILLS` or in the consciously-maintained `NO_FIRE_DRILL_YET` allowlist (debt, not silence). A fire-drill MUST drive the **production guard that decides to emit**, not hand-construct the Finding (verdict-mapping-only drills are SECONDARY). A blocking-registered code whose only producer emits it non-blocking off-pipeline is a registry/producer mismatch and MUST be reconciled (downgrade the registry entry OR wire a production blocking emit), never left.

## 7. Authority firewall (in types, not prose)

- Surface nodes/edges default `surface_only=True, effect_execution_authorization=False`; the assembler RAISES `AuthorityFirewallError` on any violation.
- `ExecutionAuthorization` is a non-granting assessment/reporting carrier. It is never a portable capability and is insufficient to permit mutation.
- Legal-state mutation crosses the firewall only through typed validation plus a satisfied phase-local admission/gate bound to the exact operation subject, state head, profile, and transaction.
- No current portable permit, lease, serialized capability, or post-write outcome grants replay authority. `ApplyOutcomeConsistency` and head-swap receipts are evidence after the fact.
- Manual claims NEVER author-set `effect_execution_authorization=True`; the decision is composer-derived from state+profile+gate.
- `confidence` MUST NOT branch replay/legal-state control flow.
- Projection rows MUST NOT carry author-set `effect_execution_authorization=True` / review/validator-status minted at projection time from deterministic extraction.
- LegalOperation / AmendmentOp SHOULD carry an authority surface (today the surface-vs-authorized distinction is positional/by-producer convention).

## 8. Identity discipline

Identity is first-class, domain-specific, and versioned. Source manifestations
are content-bound: locator, acquisition facts, artifact digest, canonical span,
and source-revision profile supply their evidence footing. Corrected source bytes MUST be re-bound to a new DigestWitness (pre/post pair).

Derived surface/evidence objects use their declared construction recipe, such
as rule id, exact input references, policy id, and candidate-population root.
Legal provision identity is different: a checked origin/continuity relation
establishes it, or an exact base state imports a horizon-limited incarnation
while leaving entity and prehistory uncomputed. An address, label, text,
content digest, or identifier does not prove legal continuity.

Forbidden in every domain: row index, tuple position, HTML ordinal, lxml object
identity, positional enumeration labels, plan/output order, and name-only
source identity. Identity-scheme changes are explicit and carry old/new
schemas, a total crosswalk for the declared retained population, and a
semantic-equivalence gate. Old identifiers retain their original meaning.

## 9. Proposition results, checking, sealing, and certificate products

If a semantic owner cannot state its exact claim, value or typed
unavailability, account root, declared population, residuals, and coverage,
that is a smell. Those facts remain proposition-specific; they are not forced
through a universal dossier.

Independent checkers consume frozen proposition computations and emit one
typed semantic outcome per required checker. A seal binds the exact claim,
computation, checker population, checker outcomes, profile, and limitations. A
retained artifact is a separate optional lifecycle object, and an outward claim
is evaluated separately. None authorizes legal-state mutation.

`lawvm.certificate.v0` remains a concrete temporal-dossier product with its
eight named roots and checker contract. It is not the architectural container
for every waist. Profile disposition and certificate status are derived, never
author-set. The central transition artifact MUST be consumed from the typed
WriteReceipt→CertifiedTreeTransition producer, not re-derived by diffing
materialized state.

## 10. What this contract forbids building

No "everything must be pure" absolutism; no universal `Thing`, `StageResult`,
or dossier that erases proposition-specific account laws; no collapse of
proposition computation, checker result, assurance seal, retained artifact,
outward claim, and admission;
no mass regex rewrite; no forcing forest-as-producer where a lens is canonical
(prefer ONE canonical producer per family, shared parser by construction); no
external providers inside the deterministic core; no benchmark-overlap-as-
objective; no source spans as semantic identity without versioning; no
viewer/packet rows as legal-state facts; no confidence controlling flow.

## 11. Vocabulary (authority)

> **This document is the normative vocabulary source for LawVM pipeline terms.** Where any other doc (AGENTS.md, the theory/constitution docs, the certificate/seam/proof-surface specs, [LAWVM_ARCHITECTURE_INDEX.md](LAWVM_ARCHITECTURE_INDEX.md)) uses an older or looser name, this section supplies the canonical definition and the reconciliation. The architecture index is the crosswalk/navigation map; it defers to this section for definitions where they conflict.

### 11.1 The four orthogonal views (not a hierarchy)

A pipeline is described four independent ways. They are **orthogonal**, not nested levels: one is an authority/truth domain, one is a verb, one is a noun, one is a contract.

- **plane** — an authority/truth domain (a *kind of truth* a value carries; its type discipline). See §11.2.
- **phase** — a verb/process step. The compiler *does* something. The canonical 11-step verb sequence lives in [AGENTS.md](../AGENTS.md) §3.1 (Acquire → … → Emit). A phase consumes one waist and emits another.
- **waist** — a noun: the canonical typed artifact boundary passed *between* phases (the narrow I/O type another phase may rely on). The canonical enumeration is §2.
- **seam** — a **stable consumer/interoperability contract** over one or more waists or projections (e.g. the provision-state seam, the certificate/checker seam, the MeVM consumer seam, the LegalSurfaceGraph export seam). A seam declares "external or downstream code may rely on this shape and version." A seam is **not** a "migration crossing" and not simply a waist: not every waist is a seam, and a seam may span several waists/projections.

Canonical sentence: *plane = authority domain; phase = process step; waist = typed artifact boundary; seam = stable consumer/interoperability contract; projection = read model; overlay = external/additive assertion layer.*

### 11.2 plane — two constitutional, six operational

There are **two constitutional planes** — the highest abstraction, the split between values and accounts:

- **state/value plane** — what LawVM computes about legal text, structure, time, source-surface facts, and materialized state.
- **proof/accounting plane** — how LawVM knows, qualifies, blocks, witnesses, explains, checks, and reports those computed values.

> Historical alias: older docs call these the **semantic** and **epistemic** planes. Prefer the new names; "semantic" is now overloaded (legal text-state vs source-surface syntax vs interpretation vs replay semantics).

For implementation safety these **refine into six operational planes** (the type-distinct set enumerated in §3), so that authority cannot bleed across them: **source, surface, legal-state, evidence, projection, overlay**. Framing: *two constitutional planes (values vs accounts) refine into six operational planes (to prevent authority bleed).* This is a refinement, not a replacement — the six do not contradict the two.

**Authority is NOT a plane.** It is a firewall *surface* carried across the planes (§7). See §11.10 for the four meanings of "authority".

### 11.3 surface (always qualified — never bare)

The word `surface` is overloaded; never use it unqualified in normative prose. Use exactly one of:

- **source-surface** — a deterministic fact explicitly visible in source text (reference expression, defined-term binding, temporal phrase, actor/modal frame, condition/exception skeleton). May be a core fact when parsed deterministically, but is not legal interpretation.
- **proof-surface** — a report/read model over evidence/accounting (e.g. an evidence/agreement report, verification matrix, residual ledger view).
- **consumer-surface (projection)** — a public or internal read model (seam row, dump row, viewer row, review packet, SQLite/parquet export). A projection never becomes source truth.

### 11.4 projection / overlay

- **projection** — a read model derived from a committed dossier; not the source of truth (§3 E). Must be re-derivable from a typed value/dossier root.
- **overlay** — an external/additive assertion layer (provider/LLM/human/registry enrichment); additive unless explicitly promoted, never hidden load-bearing state (§3 F).

### 11.5 finding / residual / residue / diagnostic / frontier / pathology

- **diagnostic** — a phase-local signal, often close to code (parser internal error, lowering warning, unparsed token span). May or may not be promoted to a finding. Diagnostic-only signals (including `confidence`) NEVER control flow.
- **finding** — a *governed*, report-facing row with kind, role, severity/disposition, scope, and source/evidence. Its **role** is one of `observation | obligation | violation`. A registered blocking finding MUST have production liveness (§6).
- **residual** — ONE typed unresolved/incomplete item that prevents, qualifies, or documents a claim (e.g. `expiry_unverified`, `manual_frontier`, `source_pathology`, `grounding_unclassified`).
- **residue** — the aggregate set or summary of residuals (residual ledger / residue summary). Do not mix `residue_ledger` and `residual_summary`.
- **frontier (FrontierWorkItem)** — a residual that carries a bounded next action (manual claim needed, source acquisition needed, doctrinal-arithmetic authority needed, public-page review needed).
- **pathology** — a source/oracle/editorial defect or non-commensurability, **not** a compiler failure. Public packets say "source/current-text contrast worth review," never "official error".

### 11.6 assertion / claim / certificate

- **assertion** — an internal/provenance object with provenance and lifecycle (ProvenanceAssertion, ExternalAssertion, OverlayAssertion, ManualCompilationAssertion). Internal/epistemic; does not self-authorize replay.
- **claim** — a public/certificate-level statement (certificate claim, `claim_kind`, public claim discipline). Reserved for the public trust boundary.
- **certificate** — a product-specific checkable artifact over a declared
  subject/scope/time/profile and exact supporting proposition results (§9). It
  is not the generic name for a checker pass or internal seal. Reserve the word
  **"certified"** for artifacts covered by a registered certificate schema,
  root, and checker contract; internal exporter success is
  `exporter_invariants_passed`, never "certified".

### 11.7 authority (four meanings — avoid the bare word)

`authority` has at least four distinct meanings. Avoid the bare word; use the qualified term:

1. **phase_owner** — which artifact owns semantics inside one phase (phase authority).
2. **effect_execution_authorization** — whether an object may mutate legal state (replay/execution authority).
3. **certificate_status** — whether a public claim is checkable under a dossier/checker (certificate/check authority).
4. **legal authority** — what courts/official publishers decide; LawVM MUST NOT claim this.

### 11.8 status (namespace it — never bare in a cross-phase schema)

Never use generic `status` in a public or cross-phase schema. Use the namespaced field:

- `certificate_status` — `clean | qualified | blocked`
- `projection_status` — `confirmed | qualified | blocked | not_applicable`
- `seam_status` — `selected | absent | expired | expiry_unverified | …`
- `resolution_status` — `resolved | statute_only | ambiguous | open | broken | unsupported`
- `authorization_status` — `authorized | blocked | not_executable | …`
- `overlay_status` — `provider_suggested | recorded_only | accepted_by_profile | …`
- `phase_status` — `produced | failed | identity | enriched | …`

**`confidence` is diagnostic metadata only — never a control signal.**

### 11.9 The one-page doctrine

> LawVM has two constitutional planes: state/value and proof/accounting. For implementation safety these refine into six operational planes: source, surface, legal-state, evidence, projection, and overlay. The pipeline is described two complementary ways: phases are verbs, waists are typed nouns — a phase consumes one waist and emits another. A seam is a stable consumer contract over one or more waists or projections. No object crosses from surface/evidence/projection/overlay into legal-state mutation without typed validation and an exact-subject, exact-state process-local admission at the owning transition boundary. No portable authorization, checker pass, seal, certificate, or claim substitutes for that gate. Every output is either a typed value, typed unavailability/residual, proposition-specific account, projection of a typed value, or assertion about one. Nothing important is allowed to be merely implicit.
