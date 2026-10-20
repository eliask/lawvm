> **Status (2026-08-23):** Current. Kind: Normative Finland phase-boundary
> target. Authority: Finland source parsing, elaboration, source compilation,
> and the handoff to shared legal-state owners. Owner: Finland frontend. Review
> base: `286ef17940b665587373336771363d0e96210977`. Successor: none.

# Finland Frontend / Elaboration Architecture

This document states the intended target architecture for the Finland replay
frontend. It is the design target going forward.

Companion specs:

- [SPEC_INDEX.md](SPEC_INDEX.md)
- [CANONICAL_OP_SEMANTICS.md](CANONICAL_OP_SEMANTICS.md)
- [LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md)
- [CONFORMANCE_CORPUS.md](CONFORMANCE_CORPUS.md)
- [CROSS_JURISDICTION_ARCHITECTURE.md](CROSS_JURISDICTION_ARCHITECTURE.md)
- [FINLAND_CLAUSE_AST_SPEC.md](FINLAND_CLAUSE_AST_SPEC.md)
- FINLAND_ELABORATION_RULES.md
- [FINLAND_PAYLOAD_IR_SPEC.md](FINLAND_PAYLOAD_IR_SPEC.md)
- [LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md)
- [LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md)
- [SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md](SOURCE_PATHOLOGY_AND_ADJUDICATION_SPEC.md)

The short version is:

- do as much as possible with a principled deterministic syntax frontend
- preserve source payload shape honestly
- keep typed elaboration source/surface-owned and state-free
- emit exact-state binding requirements or withhold graph-changing ambiguity
- compile checked source-unit outcomes into one frontend-local whole-work
  program
- plan legal time, bind exact prestate, admit the exact attempt, and keep
  transition constrained and heavily invariant-checked

This is the target architecture.

This document is normative for phase boundaries.
Current-code ownership and migration debt belong in:

- [LAWVM_ARCHITECTURE_INDEX.md](LAWVM_ARCHITECTURE_INDEX.md)

## 1. Problem Statement

Finland is not difficult only because the language is morphologically rich.
It is difficult because the publication artifacts and amendment drafting style
frequently split legal meaning across three places:

- the johtolause surface syntax
- the amendment body payload shape
- the live target statute state

That means a pure grammar is not enough, but it does **not** follow that the
right answer is ad hoc replay-time string surgery.

The live target contributes exact binding facts, not ambient authority to
recompile source meaning. If state context would change the compilation graph,
the unit is withheld or enters the bounded refinement boundary described
below.

The architectural mistake to avoid is:

- losing clause structure early
- flattening payload shape too early
- then trying to recover meaning later with free-text filters inside replay

Examples of that bad shape:

- filtering out words like `sellaisena`, `päätöksellä`, `mainitulla`
- broad whole-section operations that should have become row/item operations
- payload normalization that has to infer clause meaning because the frontend
  already erased it

## 2. Layered Architecture

Before surface parsing, the Finland compiler-source owner defines
candidate-neutral requirements, closes an exact checkpointed candidate
universe, selects one immutable source set, and reads only those exact
revisions. Parser or replay success cannot select a source, and a selected-read
or parse failure cannot trigger fallback. This upstream boundary is specified
in
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).

The intended Finland pipeline has six layers:

1. Surface Syntax Frontend
2. Payload Shape Extraction
3. Typed Elaboration
4. Source-Unit Compilation + Whole-Work Program Assembly
5. Effective-Time Planning + Exact-State Binding + Admission
6. Transition + Invariants

Each layer has a distinct contract.

### 2.1 Surface Syntax Frontend

Input:

- raw johtolause text

Output:

- a typed clause AST

This layer should capture:

- amendment action families
  - repeal
  - replace
  - insert
  - renumber / move
- target families
  - section
  - subsection
  - item
  - heading
  - intro
  - named row target
- conjunction structure
  - `X sekä muutetaan Y`
  - `X ja muutetaan Y`
  - lists and ranges
- qualifiers and modifiers
  - `sellaisena kuin ...`
  - `viimeksi muutettuna ...`
  - `päätöksellä ...`
  - `mainitulla ...`
  - language qualifiers
  - heading qualifiers

This layer should be deterministic and grammatical as far as the surface text
allows.

### 2.2 Payload Shape Extraction

Input:

- amendment body XML / source tree

Output:

- typed payload IR that preserves real source structure

This layer should preserve, not erase:

- tables and rows
- omission markers
- subsection wrappers
- content-only blobs
- malformed / suspicious structures
- attachment-only or source-incomplete situations

This layer should not pretend malformed source is clean. Shape loss should be
visible and typed.

### 2.3 Typed Elaboration

Input:

- clause AST
- payload IR
- exact immutable source/surface context dependencies

Output:

- elaborated typed amendment intents, ready for source-unit compilation
- contextual binding requirements, or a typed withheld/refinement-required
  outcome where source meaning cannot close

This phase does not read mutable legal state. Source-owned structure closes
here; exact target existence/occupancy becomes a binding requirement, while
context that could change action, payload ownership, scope, or compilation
dependencies withholds the unit or enters one separately checked bounded
pre-plan refinement.

Examples:

- sparse payload alignment
- omission expansion
- row-table reconciliation
- section/item/subsection remapping
- inflectional row-name matching
- implicit target completion from conjunction structure
- broad target -> narrow row/item rewrite only when source/payload ownership
  justifies it

This phase is allowed to be heuristic, but only under constraints:

- heuristics must be typed
- heuristics must be narrow
- heuristics must be reviewable
- heuristics must emit adjudications / hints / proof evidence
- heuristics must not silently collapse into replay execution

### 2.4 Base Origin + Source-Unit Compilation + Whole-Work Program Assembly

Input:

- exact selected base-source uses and reads, source-function assessments, and
  top-level compartments
- elaborated typed amendment intents

Output:

- one checked Finland base origin: enactment-genesis programme or imported
  legal-state snapshot, never a semantically unqualified `base_ir`
- compiled operation/effect occurrences or typed source-member terminals
- one nominal source-unit outcome/account
- one checked frontend-local whole-work program/account after all selected
  source units are assembled

By this point, replay should not still be discovering basic clause structure.
Base elaboration must also have accounted every selected base source,
compartment, and structural occurrence. A source gap remains a blocking
frontier; later amendment content cannot be copied backward into original
genesis. Exact base-origin ownership is specified in
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md).

The frontend/elaboration boundary should already have resolved:

- the closed source target claim and any finite contextual-binding requirement
- what action is happening
- whether the target is section / subsection / item / row-like item
- whether source/payload ownership justifies a broad-to-narrow rewrite

It has not resolved legal effective-time order, current target occupancy, or
mutation admission. Source compilation order is not legal history order.

### 2.5 Effective-Time Planning + Exact-State Binding + Admission

`HistoryPlan` resolves legal effective instants, branch/applicability
membership, precedence, conflicts, and withholding over the checked program.
It converts the finite contextual requirement into a conservative planning
envelope. The binder then enumerates every exact immediate-prestate occurrence
inside that envelope before selecting or rejecting. Phase-local admission
decides only whether that exact plan-bound, exactly bound attempt may enter its
isolated transition. Detailed contracts are
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md)
and
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md).

None of these phases may change the compiled action, payload, source scope, or
source membership.

### 2.6 Transition + Invariants

Input:

- exact plan-bound, bound, process-locally admitted attempts
- exact immediate prestate

Output:

- checked poststate and write receipts
- explicit adjudications, invariant failures, and lints

Transition should be the most boring layer.

It should:

- apply ops deterministically
- preserve tree coherence
- reject impossible transformations
- surface suspicious outcomes

Transition should **not** be a fallback parser or binder.

## 3. What Grammar Can and Cannot Do

### 3.1 What Grammar Should Own

Grammar should own as much of the following as possible:

- verb detection
- target family parsing
- conjunction structure
- range/list structure
- citation/modifier capture
- clause-level attachment structure
- single-row and multi-row named-target families
- heading/introduction qualification

This is where the frontend must be more principled than the current system.

### 3.2 What Grammar Cannot Fully Own

Grammar cannot fully determine meaning when:

- the payload is sparse
- the amendment body omits coordinates
- the publication shape loses table structure or wrappers
- the statute's exact current numbering/rows determine which finite candidate
  is present
- a closed source target claim could bind to multiple live candidates

So “just build a bigger grammar” is not the right answer. These facts become
typed binding requirements; if state context would instead change the source
compilation graph, the unit is withheld or enters bounded pre-plan refinement.

## 4. Why Typed Elaboration Is Necessary

Finland contains genuine underdetermination. Examples:

- a broad `1 §` target with a table body that only changes one or two rows
- a repeal+replace mixed clause where only one payload body is present
- omission markers whose source-owned expansion is incomplete without a
  declared contextual predicate
- row names appearing in inflected form while live row anchors are nominative

This is not a failure of grammar. It is a sign that the system needs explicit
source elaboration, typed binding requirements, and bounded withholding or
pre-plan refinement rather than ambient state reads inside compilation.

The elaboration phase owns:

- row-anchor matchers
- sparse payload normalization
- content-only table-row materialization
- explicit source-pathology detection
- scoped broad-to-narrow rewriting
- process-local accounting of carried live subsections on a sparse
  whole-subsection REPLACE
  (`fi.payload.subsection_replace_carried_context.v1` /
  `lawvm.finland.subsection_context_account`), which independently checks
  existing landings and never grants replay or emission authority

That keeps the architecture honest.

## 5. Replay Invariants and Universal Guardrails

Across all jurisdictions, replay should keep accumulating:

- structural invariants
- target-consumption accounting
- impossible-tree checks
- duplicate-tract warnings
- duplicate-sibling warnings
- unexpected broad-clobber warnings

These are not substitutes for a good frontend.
They are the safety net behind it.

So the universal architecture is:

- jurisdiction-specific frontend, elaboration, source-unit computations, and
  whole-work program until a second frontend proves a shared program shape
- shared canonical op/effect vocabulary where already proven
- shared planning/binding/transition constraints and lints

## 6. Design Principles

### 6.1 Preserve Information

Do not throw away:

- clause modifiers
- conjunction structure
- payload structure
- source malformedness

If something looks irrelevant now, it may be necessary later to justify a
broad-to-narrow rewrite or a proof claim.

### 6.2 Keep Heuristics Typed

The system will need heuristics.
The requirement is not “no heuristics”.
The requirement is:

- no free-floating string hacks when a typed phase can own the behavior

### 6.3 Frontload Structure, Delay Underdetermined Meaning

The frontend should parse everything that is structurally parseable.
The elaboration layer should resolve source/surface meaning. Exact-state facts
belong to binding; graph-changing context is withheld or bounded before
planning. Transition should apply, not interpret.

### 6.4 Make Every Recovery Auditable

Every recovery step should be capable of surfacing:

- what was inferred
- why it was inferred
- what source/context evidence justified it

That supports both strict mode and proof/evidence tooling.

## 7. Immediate Target Shape

Near-term implementation work should follow this order:

1. Add a Finland evidence/workqueue discipline modeled on the UK frontier:
   non-executable claim templates, `executable=false` review scaffolds, source
   witness hashes, manual-frontier status, phase-owned residual classes, and
   typed workqueue exports for cases that are not safe to replay from the
   deterministic frontend. These are evidence surfaces, not replay shortcuts.
2. Grow typed clause AST coverage for the current Finland failure families.
3. Route existing supplement logic through those typed parsers.
4. Move citation/provenance handling out of row-name blacklists and into typed
   modifier nodes.
5. Expand payload elaboration helpers for:
   - row-table mixed clauses
   - single-row content-only section payloads
   - sparse omission-driven subsection alignment
6. Keep strengthening replay invariants and duplicate-text lints.

The first item should make Finland's non-replay frontier inspectable in the
same style as UK: rows that need human/LLM/editorial interpretation must remain
non-executable until typed validation emits closed program occurrences and
their source crosswalk.

## 8. Finland Non-Executable Frontier

Finland does have a real non-executable frontier. It is narrower than the UK
frontier because the Finland source shape and current frontend are stronger,
but it should be explicit.

The rule is:

- if source/payload/context evidence does not justify one closed compiled
  occurrence or typed member terminal, the compiler should emit a typed
  frontier row, not a best-effort replay operation
- frontier rows must carry `executable=false` and `effect_execution_authorization=false`
  until typed validation admits an exact manual or LLM compilation claim into
  a source-unit computation; neither field grants replay authority
- the row must name the owning phase: source acquisition, payload extraction,
  typed elaboration, source-unit compilation, binding, transition, oracle
  comparison, or editorial adjudication

Candidate Finland frontier families:

- attachment-only or source-incomplete amendments where the operative legal
  payload is outside the machine-readable law XML
- empty operative bodies or corrigenda whose correction record is visible but
  not safely lowerable into a text or structural operation
- malformed broad section/container replacement bodies where literal replay
  would risk destructive shape loss
- sparse subsection/item payloads whose live slot assignment is not unique
  under the typed elaboration evidence order
- container payloads that overbundle standalone child sections and cannot be
  pruned with a source-proved membership boundary
- missing base-source spans such as textual `Puuttuu luvut 7-11` sentinels
  before a later amendment targets the absent region
- recodification, relabel, or section-identity drift where the executable
  source chain does not prove the migration path
- duplicate or ambiguous live targets where a closed source claim binds to
  more than one candidate (a binding terminal, not source recompilation)
- temporary, expiry, commencement, or transitional overlays where the operative
  point-in-time state cannot be proved from the current timeline
- editorial/oracle artifacts such as inline repeal stubs, synthetic eId
  renames, stale oracle ranges, or metadata-collapsed dates that affect
  comparison but are not themselves executable amendment law
- old clause grammar or semantic continuation forms that remain outside the
  current deterministic Finland clause target surface

The frontier row should include:

- source witness locator and hash when available
- bounded source snippet or payload preview
- affected statute, affected target surface, and candidate live carriers
- candidate operation families, if known
- safe default, usually "do not mutate"
- forbidden shortcut, for example "do not broad-replace the whole section" or
  "do not choose first unmatched slot"
- required proof before replay authorization
- link to the source-pathology/adjudication family that caused the block

Existing source-pathology records are therefore not only diagnostics. Some are
also candidates for non-executable workqueue export when replay would otherwise
guess.

### 8.1 Finland guidance reference packet

Manual-frontier rows may also carry guidance references. These references are
adjudication aids, not executable law and not overrides for the enacted source
text.

The default Finland packet should use:

- Lainkirjoittajan opas, for statute structure, amendment drafting,
  provisions, attachments, commencement, transitional provisions, and repeal
  technique
- Hallituksen esityksen laatimisohjeet (HELO), when a frontier row depends on
  explanatory-material structure, impact-assessment claims, or source
  justification outside the enacted amendment body
- law-drafting process and consultation guides only when the disputed row
  depends on preparatory-material provenance, hearing status, or branch context
  rather than enacted text
- Finlex source/oracle metadata notes when the problem is an editorial
  publication artifact, inline repeal stub, consolidated eId rewrite, date
  collapse, or corrigendum witness

A guidance reference on a frontier row should state:

- guide title and stable URL
- section or heading when available
- why the guidance is relevant to the source-shape or target-ontology question
- whether it supports a deterministic parser rule, a manual claim checklist, or
  only a non-binding triage hint

Examples:

- an unnumbered paragraph peer can cite Finnish statute-structure guidance as
  support for why the XML shape is not a legitimate law-unit ontology
- an attachment-only amendment can cite attachment/statute-structure guidance
  to explain why source acquisition, not replay, owns the missing payload
- commencement or transitional uncertainty can cite commencement/transitional
  drafting guidance to list the required temporal fields before replay can be
  authorized

## 9. Non-Goals

The target architecture is **not**:

- one giant grammar that pretends exact-state binding is source syntax
- pushing more semantic recovery into generic replay
- hiding malformed source behind “best effort” silent normalization
- replacing explicit typed heuristics with opaque model guesses

## 10. Practical Summary

The optimal principled shape is:

- grammar for structure
- payload extraction for honest source shape
- typed elaboration for underdetermined meaning
- canonical occurrences and typed terminals for the checked frontend-local
  whole-work program
- effective-time planning, exact-prestate binding, and phase-local admission
  before transition
- strict replay with invariants and warnings

That is the target architecture.
