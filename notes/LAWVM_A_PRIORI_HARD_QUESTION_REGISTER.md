# LawVM a-priori hard-question register

> **Status (2026-08-24):** Current architecture decision record. This document resolves
> implementation-independent questions and classifies questions that cannot be resolved by
> architecture alone. `AGENTS.md` remains the operating contract; if this register conflicts with
> it, `AGENTS.md` wins.

## 0. Purpose and closure rule

LawVM's hard questions used to be mixed together in roadmaps, jurisdiction status notes, corpus
reports, and implementation ledgers. That made a question look resolved when only one frontend or
one representation had been handled. This register separates four kinds of answer:

- **DECIDED** — architecture alone determines the answer. Implementations may still lag.
- **PROOF WORK** — the architecture is decided; deterministic code/tests/certificates must prove it.
- **EMPIRICAL** — the answer depends on a frozen corpus or performance measurement.
- **EXTERNAL** — the answer needs legal/source authority, independent human review, credentials, or
  another fact LawVM cannot manufacture.

A generalized question is *accounted for* only when it has: one owning plane, phase, and waist; a
decision; a forbidden alternative; a proof or frontier disposition; and a rule for every frontend.
“Unknown” is acceptable only as a typed residual with a bounded next action. Silence is never an
answer.

The stopping rule is generative. Audit the cross-product of:

1. six planes: source, surface, legal-state, evidence, projection, overlay;
2. eleven phases: Acquire, Clean, Parse, Extract, Normalize, Elaborate, Lower, Replay,
   Compile-timelines, Adjudicate, Emit;
3. ten waists: source identity, token structure, surface syntax, surface families, canonical op,
   apply receipt, timeline materialization, certificate, projection, overlay;
4. five failure verbs: drop, guess, widen, reorder, promote;
5. every frontend and source regime.

Every populated cell must be accepted, benign, residual, violation, or inapplicable with a reason.
This is an accounting closure rule, not a claim that future source languages contain no surprises.

## 1. Generalized decisions: source and determinism

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-SRC-01 | What is source identity? | A content-addressed manifestation plus locator, acquisition lane, retrieval facts, and bundle relationship. A URL, “latest”, filename, or database row id alone is forbidden. | DECIDED; source/source-identity. |
| G-SRC-02 | Can mutable official endpoints be identity? | No. They are acquisition locations. Pin fetched bytes and observed version metadata; later fetches are new manifestations. | DECIDED. |
| G-SRC-03 | Is “official” equivalent to semantically true? | No. Official status authorizes a source role under an explicit policy; it does not prove transcription, consolidation, or interpretation correctness. | DECIDED. |
| G-SRC-04 | May an unofficial source be used? | Yes as evidence, comparison, or overlay under a named authority regime. It cannot silently replace the jurisdiction's legal source basis. | DECIDED. |
| G-SRC-05 | How are acquisition fallbacks handled? | After semantic selection, failover may change physical provider only for the same exact selected revision/manifestation/use and expected digest under an explicit replica policy. Choosing another revision or source lane is reselection, not transport fallback; read or parser failure cannot trigger it. | DECIDED target; Finland chooser/read/fallback census and exact-replica tests open. |
| G-SRC-06 | What happens when bytes are unavailable? | The selected source remains selected and the separate selected-read computation emits unavailable or contradicted. Never synthesize empty source, reuse stale unpinned bytes, infer legal text from the oracle, or rewrite candidate/requirement outcomes because current reading failed. | DECIDED. |
| G-SRC-07 | Can cleaning alter legal content? | Only through named, witnessed, strict-rejectable rules. Transport decoding is distinguished from editorial or ontology normalization. | PROOF WORK. |
| G-SRC-08 | Can parsed trees be mutated as a repair surface? | No. Parsed XML/HTML/PDF structures are source/surface inputs. Build IR and mutate only IR through typed operations. | DECIDED. |
| G-SRC-09 | How are multi-file instruments accounted? | A bundle manifest owns membership, order, roles, hashes, and missing/duplicate members. Directory iteration is not semantics. | DECIDED. |
| G-SRC-10 | What does deterministic mean with caches? | Same pinned inputs, policy/profile fingerprints, and code revision produce equivalent dossiers. Caches may alter cost, never value or accounting. | PROOF WORK: cold/warm equivalence. |
| G-SRC-11 | May external models be required? | No. OCR/LLM/morphology/registry providers are overlays outside the deterministic spine. The spine must emit honest residuals without them. | DECIDED. |
| G-SRC-12 | When may external evidence promote? | It may become a candidate claim only through typed, proposition-specific validation. Mutation still requires exact process-local admission for the already compiled and bound attempt/current state. Provider confidence or a retained permit is forbidden. | DECIDED; highest proof-work priority. |

## 2. Generalized decisions: surface syntax and parsing

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-SURF-01 | Must every byte/token be parsed semantically? | No, but every input unit must be owned: semantic fact, benign transport/presentation, typed residue, or violation. “100% parsed” is not the objective. | DECIDED. |
| G-SURF-02 | What authorizes a legal action? | A typed construction owned by the canonical parser for that family. Raw predicates and regex matches only route or propose. | DECIDED. |
| G-SURF-03 | Regex or grammar? | One fixed predicate/extraction shape may be bounded regex; a related phrase family is one single-pass recognizer with typed residue. | DECIDED. |
| G-SURF-04 | May two parsers compete? | Only in a named observation-only shadow migration with parity criteria and deletion plan. Two replay-authoritative recognizers are forbidden. | DECIDED. |
| G-SURF-05 | Where do references become addresses? | Parsing owns typed reference syntax; resolution owns candidate bindings; only resolved legal-state carriers own addresses. Bare labels never become addresses by default. | DECIDED. |
| G-SURF-06 | What happens to unparsed operative prose? | It becomes a registered residual carrying the offending snippet and locus. It is never discarded or reinterpreted later by replay. | PROOF WORK. |
| G-SURF-07 | May later phases rescan raw text? | Only as cited witness. Once a typed owner exists, semantic reach-back is forbidden; missing meaning is repaired at the owning parser or remains residual. | DECIDED. |
| G-SURF-08 | How are overlapping constructions handled? | Parser ownership and explicit nesting/coordination rules decide. Span-overlap dedup, pattern order, or longest-match accident cannot decide law. | DECIDED. |
| G-SURF-09 | How are negation, exception, condition, and modality represented? | As typed frames attached before lowering. Dropping them into prose metadata while lowering an unconditional op is forbidden. | PROOF WORK by frontend. |
| G-SURF-10 | Can typography carry meaning? | Yes only when the source regime and parser explicitly model it with a witness. Visual layout guesses remain surface/overlay claims. | DECIDED. |
| G-SURF-11 | How are language variants handled? | Each variant is accepted or rejected with a receipt under an explicit selection policy. Filtering a language lane silently is forbidden. | DECIDED. |
| G-SURF-12 | What is parser completeness? | Total construction accounting over a declared source population, not the percentage of clauses converted to ops. | DECIDED. |

## 3. Generalized decisions: normalization, elaboration, and lowering

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-LOW-01 | What may normalization change? | Representation shape under a named equivalence/recovery rule, never action, scope, target, time, or authority implicitly. | DECIDED. |
| G-LOW-02 | Where is context admitted? | Extraction/elaboration owns payload and carried-context admission. Apply cannot smuggle a parent/container because one child was claimed. | DECIDED. |
| G-LOW-03 | When is live-state inference allowed? | Only as a declared scope-confidence rung producing candidates and findings. Explicit source scope always outranks live-unique inference. | DECIDED. |
| G-LOW-04 | Can action families be converted? | Not silently. A recovery conversion retains original intent, rule id, witness, and strict rejection behavior. | DECIDED. |
| G-LOW-05 | What is a closed canonical op? | One source-member occurrence fixes action, typed source target claim, payload/tombstone semantics, temporal/applicability metadata, provenance, lineage claim, and its account. It contains no live target, admission, or portable mutation permit. A missing load-bearing source fact yields a typed member terminal rather than a guessed op. | DECIDED target; PROOF WORK in carriers. |
| G-LOW-06 | Are frontend-local idioms core concepts? | No until at least two independent frontends prove the same semantic shape. Shared vocabulary is earned by convergent implementations, not naming similarity. | DECIDED. |
| G-LOW-07 | How are groups lowered? | Group atomicity is explicit. If source semantics couple members, one rejected member rejects/blocks the group with per-member receipts. | DECIDED. |
| G-LOW-08 | How are ranges lowered? | Preserve original typed range intent and expansion witness. Expansion cannot erase action family, omitted endpoints, exclusions, or ambiguity. | DECIDED. |
| G-LOW-09 | Can an oracle guide lowering? | It may diagnose or adjudicate after source-grounded compilation. It cannot supply missing action, target, payload, or deletion authority. | DECIDED. |
| G-LOW-10 | What is lowering success? | One closed compiled occurrence or typed member terminal plus complete evidence/residual accounting. Admission and assurance status are later propositions and do not live inside the op. | DECIDED. |
| G-LOW-11 | What owns whole-work frontend compilation? | One frontend-local source-compilation plan over the exact selected source population, proposition-specific source-unit computations with total member/output crosswalks, and one immutable checked whole-work program/account. Compiler-relevant source order is not legal effective-time order; live state becomes explicit source context, an exact-binding requirement, bounded pre-plan refinement, or a typed blocked/projection/deletion disposition. A source-order replay tree, universal context bag, or generic compiler facade is forbidden. | DECIDED target; first vertical/census open. |
| G-LOW-12 | What owns the beginning of legal history? | One checked base-origin computation over exact selected base-source roles, compartments, and a total source-to-legal account. It is nominally either an enactment-genesis programme or an imported legal-state snapshot; the planner lowers it to planned genesis waves or an exact imported seed. Enactment text is not automatically one in-force snapshot, source omission is not legal absence, later amendment content cannot be retrojected into genesis, and genesis is not fake amendment insertion into an empty state. | DECIDED target; Finland source-set/genesis shadow and imported-snapshot proof work open. |
| G-LOW-13 | What owns compiler-source selection? | One candidate-neutral requirement set over an exact compilation claim, one checkpointed complete candidate universe, one disposition per candidate, one outcome per requirement and group, and one immutable selected compiler-source set followed by exact reads. Parsing, compilation, replay, oracle agreement, and selected-read failure cannot select or substitute a source. Historical selection and currentness are separate propositions. | DECIDED target; Finland amendment-instruction vertical and predecessor deletion open. |

## 4. Generalized decisions: targeting and replay

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-APL-01 | How is a target selected? | Resolve exactly in declared scope or via a named candidate resolver. Broadening until a match is forbidden. | DECIDED. |
| G-APL-02 | What if several candidates remain? | Emit ambiguity unless a documented precedence proof distinguishes them. Python order cannot decide. | DECIDED. |
| G-APL-03 | What if target occupancy conflicts with action? | Insert-occupied and replace-absent are typed failures/recoveries. Apply cannot swap action family to succeed. | DECIDED. |
| G-APL-04 | What may one op mutate? | Only target, declared migration, declared recovery, or declared editorial-projection paths. Observed writes must be audited against that set. | DECIDED. |
| G-APL-05 | What admits mutation? | A fresh, ephemeral process-local decision bound to the exact compiled occurrence, plan attempt, binding, current-state root, profile, and isolated transaction immediately before the write. `ExecutionAuthorization`, confidence, checking, sealing, source officialness, or a landed write is not a reusable permit. | DECIDED; broad implementation remains open. |
| G-APL-06 | What does apply return? | State value plus accepted/rejected result, findings, observations, receipts, migrations, and residuals. Bare mutated state is forbidden. | DECIDED. |
| G-APL-07 | How are unsupported ops handled? | Conserved rejection/failed-op receipts. No filter may return only kept items. | DECIDED. |
| G-APL-08 | Are no-ops successful writes? | Only when the canonical semantics declare idempotence and emit a no-op receipt. Otherwise absence of mutation is failure/residual. | DECIDED. |
| G-APL-09 | Can replay repair parse meaning? | No. Replay applies closed ops; it never interprets raw instructions, payload prose, or oracle text. | DECIDED. |
| G-APL-10 | How are same-moment conflicts resolved? | By explicit legal precedence or as competing histories/ambiguity. Parser/list/dict order is forbidden. | DECIDED. |
| G-APL-11 | When is permissive recovery acceptable? | Only with named finding, witness, declared recovery path, and strict-mode rejection/blocking. | DECIDED. |
| G-APL-12 | What proves mutation success? | A write receipt bound to op/target/before/after plus observed-write and boundary checks. Similar final text is not proof. | PROOF WORK across frontends. |

## 5. Generalized decisions: time, identity, and lineage

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-TIME-01 | What is provision identity? | Relation-first and domain-bound. Every subject is established by a checked relation, imported over an exact declared locus set as a horizon-limited incarnation with entity/prehistory uncomputed, or explicitly unresolved. Identifiers name that outcome; position, address, text, digest, ordinal, object identity, and `expr#N` do not establish it. The first executable proof is imported bootstrap, then same-slot Replace continuity, then reassignment. | DECIDED target; exact consumer census and first Finland bootstrap/continuity shadow open. |
| G-TIME-02 | Is an address an identity? | No. Address is a time-varying assignment occurrence. A checked transition closes/opens assignments and decides continuity using exact source binding and complete destination occupancy. Distinct ordered, non-overlapping assignments may validly return the same subject to a prior address; a timeless address-transition DAG is not identity history. | DECIDED. |
| G-TIME-03 | What happens when identity schemes change? | Emit a schema-versioned total old-to-new crosswalk for the declared retained population, guarded by semantic-equivalence checks before consumer migration. Old identifiers retain their meaning; silent rekeying is forbidden. | DECIDED. |
| G-TIME-04 | How are repeal and reinsertion modeled? | A first qualified repeal removes one exact positive occupant and opens checked address-locus negative state. Incarnation closure and assignment termination are separate, later identity-qualified facts. A checked new assignment closes the address gap without reopening an old incarnation; same label/address proves neither continuity nor revival. Null content, tombstones, and a missing positive map row prove no negative fact. | DECIDED target; current absence census and first frontend-local shadow open. |
| G-TIME-05 | How are moves and renumbers modeled? | A frontend emits a source-owned lineage claim; after imported identity and same-slot continuity qualify, the exact atomic structural/identity transition owns continuity, assignment closure/opening, and collision outcome. `MigrationEvent` may only project a checked result for compatibility; materialization selects and never reconstructs lineage. A current-head census must select the first real reassignment witness. | DECIDED target; reassignment witness and implementation open. |
| G-TIME-06 | What if commencement is contingent or unknown? | Represent the condition/frontier upstream; do not guess a date. Materialization selects a committed conditional branch only under a profile that owns it, otherwise it withholds or reports unavailable. | DECIDED. |
| G-TIME-07 | How are expiry and temporary provisions selected? | History owns typed effective intervals, background/overlay relations, and the expiry consequence. Materialization selects those facts under one legal horizon; an independent comparison horizon is a separate evidence query, never a legal-PIT default. Current oracle presence grants nothing. | PROOF WORK. |
| G-TIME-08 | How are same-date events ordered? | Legal precedence/sequence facts are typed. Incompatible events without proof remain competing histories. | DECIDED. |
| G-TIME-09 | Can materialization hide active descendants? | No without an explicit semantic event/projection rule and accounting. Parent presentation cannot destroy child state. | DECIDED. |
| G-TIME-10 | What is a PIT answer? | For one closed request and final-result-backed frozen history subject: a total locus/candidate selection, immutable selected-state cut, total snapshot relations, and either a complete assembled legal-state value or a withheld/unavailable result, all with a complete derivation account. The first profile counts one base-root locus plus independently selectable timelines and admits complete-subtree snapshots only. A partial cut is diagnostic only. Checker and publication results remain separate; bare text is a projection. | DECIDED target; first-profile census and observation-only subject work open. |
| G-TIME-11 | What is a closed legal-state value? | For one exact work expression and closed value profile: a complete multi-compartment legal forest, legal topology and profile-owned normative components, finite declared locus universe partitioned into positive or explicit negative occupancy, and profile-required current identity/applicability components. Time, predecessor, branch/scenario, event history, evidence, and publication qualify or explain the value but do not enter value equality. Only a produced closure outcome carries a value; partial state is withheld, unavailable, or contradicted. | DECIDED target; UK normative-table component observation exists, but whole-value implementation and serving cutover are open. |
| G-TIME-12 | What owns effective-time history planning? | One pure nominal computation over a checked whole-work program and base origin, exact actual or scenario history domain, knowledge checkpoint, temporal/applicability/conflict policies, and complete member/relation/group/contribution populations. It owns legal moments, waves, partial order, withholding, and conservative binding envelopes; it never reads mutable state. An envelope bounds but is not the exact immediate-prestate candidate population, and a deterministic linearization is not legal precedence. | DECIDED target; incumbent fixed-date extraction and predecessor deletion open. |
| G-TIME-13 | What closes the mutation transaction? | The exact immediate prestate yields a complete in-envelope candidate population and exactly-one/non-positive binding; a fresh stack-local gate is evaluated inside an isolated transaction immediately before one witnessed action-family write. Every profile-required structural, topology, identity, assignment, and legal-negative consequence commits together or all roll back. The producer emits a nominal computation/account; a detached checker reconstructs candidates and the actual diff without executing the operation. Retained admissions, dry-run successor states, and two semantic executors are forbidden. | DECIDED target; Finland whole-section Replace convergence is the first vertical. |
| G-TIME-14 | What owns legal topology and address-space closure? | Exact source structure first receives a total source-topology account and a frontend-owned source-to-legal relation. Legal state then owns a complete ordered forest of declared loci separately from positive occupancy, explicit negative occupancy, and identity assignments. Transitions emit closed topology consequences; PIT consumes the forest without inventing parents; publication may add wrappers only one way. Current `LegalAddress` remains a one-way locator projection during migration, never identity or a peer topology owner. | DECIDED target; Finland post-PIT fold/wrapper repair is the witnessed predecessor, and the first transparent-wrapper source/state/materialization cutover is open. |

## 6. Generalized decisions: evidence, adjudication, and certificates

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-EV-01 | Does evidence authorize because it accumulates? | No. Evidence is monotone accounting; authority changes only at an explicit proof boundary. | DECIDED. |
| G-EV-02 | What must promotion bind? | Each link binds the exact subject and state it claims: source use, candidate population, compiled occurrence, plan/binding, transition proof, and direct-consumer result. Evidence never self-promotes; mutation requires a fresh exact-state admission at its own phase. | DECIDED target; highest PROOF WORK. |
| G-EV-03 | Can a dry run authorize replay? | No. It is evidence about predicted transition behavior under pinned inputs. Only the fresh process-local admission at the real write boundary can admit the exact attempt. | DECIDED. |
| G-EV-04 | Can oracle agreement authorize replay? | No. It is an adjudication fact and regression surface; it may classify a result but cannot retroactively mint source meaning. | DECIDED. |
| G-EV-05 | How is disagreement classified? | Deterministic compiler gap, manual-compilation frontier, oracle-suspect, source pathology, or comparison non-commensurability. Every row is owned. | DECIDED. |
| G-EV-06 | What is an independent proof path? | Disjoint enough in source, parser/engine lineage, and failure modes for the stated claim. Two outputs sharing the decisive representation are not independent. | DECIDED; independence is claim-relative. |
| G-EV-07 | What does a certificate prove? | Only its product-specific declared claim set under pinned inputs, result/account roots, profile, checker population, and limitations. There is no universal dossier, and a certificate never proves law beyond its claim or grants mutation. | DECIDED. |
| G-EV-08 | Must the checker be independent? | Yes: small deterministic transition checker, no frontend parser, no rendered/oracle reach-back, mutated-certificate rejection. | DECIDED; PROOF WORK. |
| G-EV-09 | How are retractions/corrections handled? | Append typed supersession/retraction events; never erase the earlier evidence row. Downstream claims re-evaluate dependency status. | DECIDED. |
| G-EV-10 | What is strict mode? | A policy that blocks named uncertainty/recovery/authority gaps while preserving their receipts. It is not “raise on every warning.” | DECIDED. |
| G-EV-11 | What does human review contribute? | A typed external adjudication with identity, protocol, blinded inputs where needed, verdict, and dependency. It is not infallible authority. | DECIDED. |
| G-EV-12 | What does an LLM contribute? | Candidate claims and structured analysis only; deterministic validators decide admissibility. Model self-confidence has no execution semantics. | DECIDED. |
| G-EV-13 | Is there one common computation result type? | No. One shared lifecycle owns exact claim, producer, computation reference, independent check, assurance seal, optional retention, and reuse law. Each proposition owns nominal closed outcomes, a complete account, a nominal check, and a checked wrapper; a universal runtime result bag or dynamic pairing registry is forbidden. | DECIDED; family cutovers remain open. |
| G-EV-14 | When may a checked computation be retained or reused? | Only for a named maintained consumer under a separate retained-artifact identity, strict codec/lifecycle, exact current claim/producer/dependency/check match, and whole-account cold/warm parity. Storage IO belongs to a boundary; reuse never grants mutation or publication admission. If no real consumer exists, bank evidence and delete the scaffold rather than inventing demand. | DECIDED target; retained-consumer census open. |
| G-EV-15 | What proves a prior computation is reusable for the current request? | A stage-qualified, complete current dependency closure: semantic claim dependencies, present-time freshness obligations, and artifact mechanics remain distinct; freshness is reevaluated now; exact checked reuse compares the whole computation/account; population incrementality freshly enumerates current units, retains removed-prior rows, and rebuilds the aggregate. Unknown dependencies or unproved fanout block reuse conservatively. | DECIDED target; first production contract qualification open. |

## 7. Generalized decisions: projection, overlay, and public surfaces

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-PROJ-01 | Is a projection a source of truth? | No. It is reproducible from the exact committed proposition computation/account or product-specific sealed/retained artifact it names. Importing viewer/parquet/SQLite rows as legal state is forbidden. | DECIDED. |
| G-PROJ-02 | What must a projection declare? | Schema id/version, exact source computation/account or sealed/retained-artifact root, selection/profile, coverage, authority semantics, and omitted/residual counts. | PROOF WORK. |
| G-PROJ-03 | May projection cleanup change state? | No. Editorial rendering rules are typed and affect presentation only unless separately authorized as legal-state operations. | DECIDED. |
| G-PROJ-04 | What is an overlay? | External/enrichment assertion linked to canonical identities, default `effect_execution_authorization=false`, replaceable without changing deterministic output. | DECIDED. |
| G-PROJ-05 | Can an overlay be copied into core state? | Only through explicit promotion with proof; field copying or truthy flags are forbidden. | DECIDED. |
| G-PROJ-06 | How are schema changes handled? | Versioned schema plus compatibility/migration declaration; public roots are registered by a monotone ratchet. | DECIDED. |
| G-PROJ-07 | What is a CLI report? | An operator projection, not authority. It must label scope, denominator, skips, source horizon, and authority regime. | DECIDED. |
| G-PROJ-08 | Can benchmark output be replay input? | No. Saved runs are evidence for regression/adjudication only. | DECIDED. |
| G-PROJ-09 | What can be omitted from public output? | Sensitive payloads may be withheld, but their existence, count, digest/commitment, status, and withholding reason stay accounted. | DECIDED. |
| G-PROJ-10 | What is public API stability? | Only explicitly registered schemas/seams are compatibility surfaces. Internal Python objects and incidental CLI formatting are not stable unless declared. | DECIDED. |

## 8. Generalized decisions: performance, operations, and maintenance

| ID | Hard question | Decision and forbidden alternative | Disposition |
|---|---|---|---|
| G-OPS-01 | May performance remove accounting? | No. Findings, rejected ops, strict checks, and proof data cannot be optimized away. Optimize representation/indexing, not honesty. | DECIDED. |
| G-OPS-02 | How are performance causes established? | Profile the production single-statute path first. Code-reading intuition is not evidence. | DECIDED. |
| G-OPS-03 | How are source-root caches bounded? | Register and evict after the source's final effect in `try/finally`; retaining parsed roots across a run is a defect. | DECIDED. |
| G-OPS-04 | What makes a benchmark comparable? | Pinned revision, source snapshot, selection horizon, profile, authority regime, denominators, exclusions, and diagnostics. | DECIDED. |
| G-OPS-05 | What makes a guard real? | A production-path violating witness that fires the diagnostic. Unit-testing the predicate alone is insufficient. | DECIDED. |
| G-OPS-06 | How are legacy exceptions handled? | Baselines can ratchet down, never justify new violations. Scoped legacy debt has owner and deletion condition. | DECIDED. |
| G-OPS-07 | When is refactoring justified? | After a repeated phenomenon is understood; the third same-shaped fix triggers extraction. Premature cross-jurisdiction abstraction is forbidden. | DECIDED. |
| G-OPS-08 | What is “done”? | Target repro changed as predicted, family tests pass, real witness checked, diagnostics/strict behavior stated, canonical affected/full gate green as required. | DECIDED. |
| G-OPS-09 | How are generated artifacts treated? | Regenerable outputs are projections with source inputs and generator version. Hand-edited generated truth is forbidden. | DECIDED. |
| G-OPS-10 | How are dead semantic modules treated? | Dead/test-only semantic code is not implementation evidence. Production reachability is part of completion and is ratcheted. | DECIDED. |

## 9. Cross-jurisdiction decisions

| ID | Hard question | Decision | Disposition |
|---|---|---|---|
| G-XJ-01 | What belongs in core? | Only proven-shared semantic carriers, tree/replay/timeline primitives, authority/evidence contracts, and invariant machinery. | DECIDED. |
| G-XJ-02 | What remains local? | Acquisition, source pathology, drafting grammar, payload normalization, elaboration, lowering, and oracle adjudication. | DECIDED. |
| G-XJ-03 | May similar legal traditions share a parser layer? | Not without demonstrated identical construction shapes and proof obligations. “Westminster” or “Nordic” is not an implementation interface. | DECIDED. |
| G-XJ-04 | What must all frontends share? | Conservation, typed authority, exact mutation boundaries, receipt semantics, lineage/PIT semantics, and honest benchmark metadata. | DECIDED. |
| G-XJ-05 | Must every frontend reach replay? | No. Source-only, parse-only, dry-run, or evidence-only maturity levels are valid if labeled and denominators are honest. | DECIDED. |
| G-XJ-06 | How is frontend maturity compared? | By phase/waist closure and residual populations, not one score or feature checkbox. | DECIDED. |
| G-XJ-07 | Can a reference frontend dictate all schemas? | No. Finland stress-tests boundaries; shared shapes emerge from at least one other independent frontend. | DECIDED. |
| G-XJ-08 | What is a portable conformance case? | Jurisdiction-neutral canonical op/tree/time/invariant semantics; local-language parsing cases remain frontend conformance. | DECIDED. |

## 10. Domain sweep: hardest remaining questions after generalized closure

The generalized answer applies to every row below. These are not invitations to invent a second
architecture; they identify the domain fact or implementation proof still missing.

### 10.1 Core IR, replay, time, evidence, and certificates

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-CORE-01 | How is the full promotion chain bound? | Implement one typed authorization subject spanning source units, candidate set, op materiality, policy, dry run, and agreement/adjudication. Strict replay rejects any missing link. |
| D-CORE-02 | Are canonical ops semantically closed? | Audit every constructor; unresolved target/time/payload/authority becomes a blocked candidate, not a partially executable op. |
| D-CORE-03 | Are receipts sufficient for an independent checker? | Define closed transition leaves and mutated-certificate rejection; receipts cannot depend on compiler-private objects. |
| D-CORE-04 | Is identity intrinsic across all stored objects? | Remove positional ids at semantic waists; publish versioned crosswalks when schemes change. |
| D-CORE-05 | Is temporal selection total? | Generate the expiry/temporary/contingent/same-day/repeal-reinsert lattice and require value plus residual/competing histories. |
| D-CORE-06 | Are authority regime and branch orthogonal? | Prove draft/enacted/consultation branches cannot be selected by authority strings or projection defaults. |
| D-CORE-07 | Can projections be deleted and rebuilt? | Round-trip dossier-to-projection tests; no legal-state consumer may depend on a projection store. |
| D-CORE-08 | Are all public carriers typed? | Continue the boundary ratchet; dynamic JSON shape stays private adapter plumbing. |
| D-CORE-09 | Does one closed profile commit all and only legal state? | Build the finite compartment/component/locus denominator, prove value/head and state/event-history separation, migrate open attrs by qualified family, and require direct-versus-materialized root parity. The current UK table-geometry observation is the first bounded component candidate, not a whole-state claim. |

### 10.2 Finland

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-FI-01 | Why did the historical 84,920 scope-confidence headline appear? | **Resolved for the known gap cohort; current-head accounting is the authority.** The eight historical residuals (six `recovered:body`, two `recovered:scope`) were closed by typed producer-family witnesses and the current full census records zero remaining legacy-gap rows. The current residual population is separately measured and must not be relabeled as the old headline; every future family closure still requires a source witness, typed scope rung, and saved census comparison. |
| D-FI-02 | How are 1,184 HE cells reduced? | Extend the single independent AKN parser by construction family; retain every unresolved cell and compare the full saved census. |
| D-FI-03 | Does HE operation equality scale beyond 2023? | Frozen stratified all-year manifestation, per-year conservation, separate native-operation and wire-payload claims. |
| D-FI-04 | Is visible-PDF exactness established? | No. Complete the registered blind human 44/44 audit or preserve K-22A. Machine reuse of the same representation is not independence. |
| D-FI-05 | Can statute PDF/XML comparison generalize? | Acquisition/provenance first; the one-statute RX=0 pilot authorizes no semantic conclusion. |
| D-FI-06 | Are johtolause and payload grammar singular? | Finish shadow parity and delete redundant recognizers; unmatched families remain typed residue. |
| D-FI-07 | Are migrations truly core-owned? | Remove late Finland materialization compensations only after migration and PIT equivalence tests. |
| D-FI-08 | Which oracle disagreements are compiler gaps? | Node-level classify all regressions above threshold into deterministic/manual/oracle-suspect; similarity never authorizes deletion. |

### 10.3 United Kingdom

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-UK-01 | Can the effects feed close canonical operations? | Per effect family: source witness, extent/commencement, exact target/payload, rejection receipt. Current residual population forbids a consolidated-state claim. |
| D-UK-02 | How are extent and commencement composed? | Typed temporal/scope frames before lowering; unknown/conditional facts block or branch, never default UK-wide/in-force. |
| D-UK-03 | How are Multiple Choices pages treated? | Typed source pathology and repair acquisition lane; cached ambiguity pages cannot masquerade as XML. |
| D-UK-04 | Is the version graph identity-safe? | Pin manifestations and intrinsic provision lineage; URL/version ordinal is not identity. |
| D-UK-05 | When may dry-run promote? | After source-complete family proof and exact transition certificate; oracle match alone remains adjudication. |
| D-UK-06 | Are 12,556 residual tiers reducible? | Census by construction/source/temporal blocker and solve largest deterministic families; retain manual/source frontiers. |

### 10.4 United States federal

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-US-01 | What closes 22,050 unresolved targets? | Canonical target grammar by citation family, exact scoped resolver, no broad search. |
| D-US-02 | What closes 23,546 unlowered effects? | Typed multi-operation composition and payload/action families after target grammar, not apply tuning. |
| D-US-03 | How do Statutes at Large and USC relate? | Promulgated act is amendment source; annual USC is a versioned comparison/oracle regime with explicit editorial authority. |
| D-US-04 | How are notes, tables, appendices, and positive-law status represented? | Explicit compartments/source roles; no body-section default or silent exclusion. |
| D-US-05 | Can geo-blocked/unavailable acquisition be hidden? | No; source frontier with archived manifestation alternatives and honest coverage denominator. |
| D-US-06 | When is replay claimable? | Only after target/lowering conservation, receipts, temporal events, and PIT witnesses across predeclared strata. |

### 10.5 New Zealand

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-NZ-01 | How do history notes and `<amend>` payload nodes combine? | Local typed witness relation; do not abstract into a UK/NZ parser layer. |
| D-NZ-02 | What promotes dry-run candidates? | Per-family source proof, closed canonical op, authorization subject, mutation receipt, and PIT certificate. |
| D-NZ-03 | How are reprints/version windows pinned? | Immutable manifestation selection and explicit before/after roles; `/latest` is forbidden identity. |
| D-NZ-04 | What does ~11% coverage mean? | Diagnostic phase closure only; publish full denominator and blocker families, not “11% of law correct.” |
| D-NZ-05 | How are savings/transitional clauses handled? | Typed conditions/manual frontiers until deterministic grammar and temporal semantics prove them. |

### 10.6 Estonia

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-EE-01 | Are source manifestations and versions complete? | Source-closure census by act/version/lane with missing manifestations conserved. |
| D-EE-02 | Are blocking guards live? | Every rule id needs a production fire-drill or shrinking, owned debt record. |
| D-EE-03 | Is occupancy blocking representative? | Corpus measurement plus negative cases; one frontend's block mode does not prove shared readiness. |
| D-EE-04 | Are migrations/PIT source-faithful? | Real renumber/move/rebirth witnesses with migration and materialization assertions. |
| D-EE-05 | Are oracle disagreements classified? | Source-first deterministic/manual/oracle-suspect rows, never score-only repair. |

### 10.7 Norway

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-NO-01 | Is commencement complete? | Evidence plan and candidate phrases remain surface claims until source-grounded temporal events validate. |
| D-NO-02 | Are rich recovery rules over-authoritative? | Each recovery carries rule/witness/strict behavior and declared paths; no recovery-by-text-equality. |
| D-NO-03 | Are source and oracle roles legally correct? | Jurisdiction-specific authority ledger before similarity claims. |
| D-NO-04 | Are moves/renumbers intrinsic? | Migration-event and PIT regressions with stable ids, not address rekey. |
| D-NO-05 | Is performance bounded? | Profile slow statutes; index repeated tree/source lookups without deleting evidence. |

### 10.8 Sweden

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-SE-01 | Is official PDF reading source-faithful? | Manifestation and transcription provenance; OCR/vision is overlay unless independently validated. |
| D-SE-02 | Are recovery ladders strict-safe? | Named findings, strict rejection, total receipts, negative nearby constructions. |
| D-SE-03 | Does a low sample mismatch generalize? | Frozen representative corpus with authority-aware denominators; no extrapolation from a 500-act sample. |
| D-SE-04 | Are observed-write audits complete? | Promote from observation only after corpus-clean measurement and production guard-liveness. |
| D-SE-05 | Are temporal/lineage cases covered? | Real commencement, repeal/reinsert, renumber, and collision witnesses. |

### 10.9 European Union

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-EU-01 | What is the instrument/version authority model? | Pin CELEX/work/expression/manifestation roles and language/version selection; labels are not identity. |
| D-EU-02 | How are corrigenda distinguished from amendments? | Typed source/event families with precedence and lineage; neither is generic text replacement. |
| D-EU-03 | How are multilingual variants conserved? | Explicit selection/rejection receipts and non-commensurability findings; no silent preferred-language filter. |
| D-EU-04 | How are applicability, entry into force, and transposition separated? | Distinct temporal/legal concepts; frontend emits typed facts, core materializes only the modeled axis. |
| D-EU-05 | When can EU replay claim legal state? | After operation, target, temporal, receipt, and certificate closure for a declared instrument stratum. |

### 10.10 Open-law/starter, substrate, evidence tools, and public APIs

| ID | Remaining question | Accounted answer / next proof |
|---|---|---|
| D-OPEN-01 | What is the minimum frontend? | Declared source regime, typed source identity, total parse/residue, closed op or honest non-replay status, evidence and coverage output. |
| D-OPEN-02 | Can adapters use dynamic JSON? | Only privately at I/O; convert immediately to typed carriers and reject unknown load-bearing fields. |
| D-SUB-01 | Can substrate/model-derived structure authorize semantics? | No; substrate observations are evidence/overlay until a typed parser/validator promotes the claim. |
| D-SUB-02 | How are model/code derivations reproduced? | Pin model/config/input hashes, environment facts, output commitments, and validator result; deterministic spine remains usable without them. The substrate and Finland textual-relation builders require concrete source/target bytes and independently revalidate the edit-script hashes, content id, replay output, and copy-coverage accounting before emitting an evidence-plane relation; a caller's prior replay claim remains evidence only and never grants mutation permission. |
| D-EVID-01 | Can evidence reports become a second database of truth? | No; reports derive from committed dossiers and preserve source ids/dependencies/retractions. |
| D-API-01 | Which schemas are public? | Only registered schema roots/seams; every addition declares plane, source root, compatibility, and authority semantics. |
| D-CLI-01 | How are operator commands scoped? | Help text states single-item vs corpus role, network/mutation behavior, output authority, and safer adjacent command. |
| D-CI-01 | What does CI prove? | Only the declared bounded gates and witnesses. Skipped network/slow corpora remain explicit empirical work, not implied green coverage. |
| D-SEC-01 | How are sensitive legal/source artifacts handled? | Withhold payload where required while retaining commitments, counts, lineage, and access-policy findings. |
| D-REL-01 | What can release docs claim? | Phase/waist maturity and frozen evidence only; no jurisdiction “done”, no score-as-correctness, no dead-module capability. |

## 11. Execution order for the analysis-first tranche

The following work is mainly design, registry reconciliation, and proof-obligation specification;
it does not depend on running corpora:

1. Close the **promotion subject** design (G-EV-02/D-CORE-01) and make the five-link chain one typed
   contract rather than several adjacent reports.
2. Close the **certificate checker transition vocabulary** (G-EV-08/D-CORE-03), including the
   mutated-certificate rejection matrix.
3. Close the **identity and temporal algebra** (G-TIME-01..10/D-CORE-04..06), including rebirth,
   collision, conditional time, and crosswalk rules.
4. Close **projection/overlay schema declarations** (G-PROJ-01..10): every public schema declares
   plane, source root, authority, coverage, rebuild path, and compatibility.
5. Reconcile the **spec index**: missing files are gaps, not implicit contracts; stale paths must be
   removed or restored deliberately.
6. Produce a **frontend maturity matrix by waist**, using `not started / residual-producing /
   candidate-producing / dry-run-proven / replay-authorized / certificate-checked`; never reduce it
   to a percentage.
7. For each frontend, write the source-authority and oracle-role decision before choosing parser or
   score work.
8. Only then execute empirical family censuses, corpus scaling, performance profiles, and external
   audits. Their outputs update evidence, not the architectural decisions above.

## 12. Questions architecture cannot honestly answer alone

The register deliberately refuses to manufacture these answers:

- whether a particular official consolidation is legally authoritative in a jurisdiction;
- whether an ambiguous savings/commencement clause has one legally compelled reading;
- whether pixels faithfully show a disputed glyph without an independent reading protocol;
- whether a frozen sample represents the full corpus;
- whether an oracle disagreement is editorial error without examining source witnesses;
- whether a performance hypothesis is correct without a profile;
- whether a recovery rule is corpus-safe without negative and real-corpus witnesses.

Each is nevertheless fully *accounted*: it is EXTERNAL or EMPIRICAL, has an owning phase/plane, and
must terminate in a typed frontier until its named evidence arrives. This is the difference between
an unresolved legal fact and an unresolved architecture.
