> **Status (2026-08-23):** Current. Kind: Normative high-level model.
> Authority: constitutional scope and hard boundaries. Detailed vocabulary is
> owned by `LAWVM_PIPELINE_CONTRACT.md`; detailed phase/proposition ownership is
> owned by `LAWVM_SEMANTIC_SPINE.md`. Owner: LawVM semantic architecture.
> Review base: `b2f9d3e2a73a7de272e6902fc4c5fa1072661cfb`.
> Successor: none.

# LawVM Constitution

Status: normative, implementation-near, and allowed to lead the code.
Purpose: define what LawVM is, which boundaries are hard, what the semantic authority is, what kinds of recovery are allowed, and what the system may honestly claim.

> Vocabulary follows `LAWVM_PIPELINE_CONTRACT.md` (the normative term owner); this document supplies the high-level model and defers to the contract on term definitions. The two-plane and three-waist models below are the constitutional view; their operational refinements (six planes, ten waists, the authority firewall) live in the contract and are pointed to inline. `LAWVM_ARCHITECTURE_INDEX.md` holds the crosswalk.

**LawVM is a compiler for hostile, underspecified legal delta sources.**

Not mainly a parser, not mainly a replay engine, not mainly an oracle diff tool.
A compiler. The source language is legislative amendment language and adjacent structured effect artifacts. The target is correct legal text-state across time, plus explicit evidence for how that state was derived.

---

## 1. Domain and scope

LawVM computes the **text-state layer** of law.

It answers questions like:
- what does provision P say at date D,
- which source act changed it,
- what temporary or permanent versions govern,
- and what chain of effects produced the current wording.

It does **not** by itself settle the full normative layer:
- purposive interpretation,
- doctrinal consequence,
- policy balancing,
- or court-like legal reasoning beyond the compiled text-state substrate.

Those may be built on top. They are not part of the core constitutional contract.

---

## 2. Two planes

LawVM computes two interleaved constitutional planes. They refine into the six operational planes (source, surface, legal-state, evidence, projection, overlay) of `LAWVM_PIPELINE_CONTRACT.md` §3.

### State/value plane (historically: semantic plane)

Legal meaning at the text-state level and legal state over time.

```text
SourceBundle
  -> ClauseSurface
  -> PayloadSurface
  -> ElaboratedIntent
  -> SourceCompilationPlan
  -> source-unit CanonicalEffects / typed terminals
  -> checked whole-work CompiledProgram
  -> effective-time HistoryPlan
  -> exact-prestate Binding
  -> phase-local Admission
  -> CheckedTransition
  -> frozen history / Timeline
  -> PIT Materialization
```

### Proof/accounting plane (historically: epistemic plane)

Why the system believes the state/value result.

```text
ParseWitnesses
  -> Observations
  -> Obligations
  -> Adjudications / Pathologies
  -> Claims
  -> EvidenceBundle
```

Every state/value stage emits proof/accounting artifacts through its current
typed result carrier. The maintained target is a proposition-nominal closed
outcome plus its exact account, under a separate exact claim and producer,
followed by a separate nominal check; there is no universal result dossier.
The two planes are interleaved, not sequential.

---

## 3. Three hard waists

These are the stable contracts. Code above a waist may change freely without forcing changes below it, and vice versa.

> These three hard waists are the **replay-core subset** of the ten full-pipeline waists enumerated in `LAWVM_PIPELINE_CONTRACT.md` §2. They are not replaced by the ten; they are the load-bearing core the rest refine around.

### Waist 1: Clause surface

The typed clause AST for amendment instruction language.

Minimum role:
- preserve clause family distinctions,
- preserve verb grouping,
- preserve heading / intro / text-patch distinctions,
- preserve local provenance,
- avoid premature flattening.

Current implementation center: `src/lawvm/core/clause_ast.py`

### Waist 2: Payload surface

The amendment body after source-local normalization, before source-owned typed
elaboration and source-unit compilation.

Everything above PayloadSurface is pure amendment-artifact analysis.
Source elaboration below it remains source/surface-owned and state-free until
the exact-prestate binding proposition.

Source-local above the waist includes:
- XML-to-IR conversion,
- wrapper cleanup,
- intro/list collapse,
- omission marker preservation,
- source-shape normalization.

After this waist, source-owned alignment, slot ownership, row matching,
container classification, and broad-to-narrow recovery may proceed only from
exact immutable source/surface dependencies. Exact target existence and
occupancy become binding requirements; graph-changing state context withholds
the unit or enters one bounded non-mutating pre-plan refinement.

Current implementation center: `src/lawvm/core/payload_surface.py`

### Waist 3: Checked source program to admitted transition

The historical canonical-execution waist refines into whole-work program,
effective-time plan, exact-prestate binding, phase-local admission, and checked
transition owners.

The whole-work program binds one checked base origin: either an enactment-
genesis programme or an imported legal-state snapshot. It never treats a bare
source-normalized tree as an automatically simultaneous initial state, and a
source gap cannot become legal absence or be filled from later amendment text.
The detailed base boundary is
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md).

The stable fact is not the exact class name. The stable fact is this boundary:
**transition consumes only an exact plan-bound, exactly bound,
process-locally admitted attempt—not amendment XML, parser fields, a bare
compiled occurrence, or ad hoc live-state rediscovery.**

Today most families still cross this region through compatibility
`ResolvedOp`/typed intent/effect carriers, while one Finland family has a
direct checked transition. The maintained target is a checked frontend-local
whole-work program followed by the separate legal-state propositions above,
not one universal effect/result bundle.

Current implementation center: `src/lawvm/finland/ops.py`, `src/lawvm/core/canonical_intent.py`, effect-intent lowering.

### Internal bridge: Elaborated intent

Not a public waist but a first-class typed product.
It is the output of source-owned meaning recovery and an input to nominal
source-unit compilation. State-specific target facts become contextual binding
requirements rather than ambient elaboration inputs.

Current implementation center: `src/lawvm/finland/elaborated_group.py`
(`ElaboratedGroup`), consuming Core payload-surface primitives.

---

## 4. Semantic authority

### The semantic center is the typed legal-state spine

The semantic authority is not the replay tree and not the rendered PIT text.
Those are derived views.

The semantic center is the forward-only chain from a checked base origin and
compiled occurrences, through exact planning/binding/admission and checked
transitions, into frozen legal-state, identity/history, and selection facts.
The typed effect layer is the program at the front of that chain:
- **structural effects**: replace / insert / repeal / relabel / move,
- **text effects**: explicit text-patch operations,
- **temporal/applicability claims**: commence / expire / suspend / revive /
  applicability, each only where its owning construction family is qualified.

Today these are still represented through several adjacent types
(`LegalOperation`, `CanonicalIntent`, effect intents, `ResolvedOp`). The
constitutional direction is that frontend-nominal source-unit computations
assemble one checked whole-work program/account, while downstream owners remain
type-distinct.

### Runtime views are projections, not independent authorities

- timelines / temporal graphs are derived serving history/index products,
- PIT materialization closes one exact request and frozen history subject,
  totally selects already-owned version/assignment/negative-space facts into
  an immutable cut, and purely composes a legal-state value or withholds it,
- Finlex-style editorial displays are presentation projections.

Materialization does not infer moves, reconstruct lineage from migration-event
chains, repair targets, rescan source text, or choose between raw and rekeyed
histories. Those facts must already be owned upstream or remain unavailable.
Incomplete selection may produce a diagnostic cut, but never a degraded value
in the completed legal-state slot. Rendering and `IRStatute` compatibility
projection happen only after legal-state selection and assembly. The detailed
subowner is
[LAWVM_MATERIALIZATION_CONTRACT.md](LAWVM_MATERIALIZATION_CONTRACT.md).

No lower layer may silently reinterpret or overwrite the meaning already established above it.

This non-reinterpretation rule is enforced in types by the **authority firewall** of `LAWVM_PIPELINE_CONTRACT.md` §7: surface/evidence/projection/overlay objects default to `surface_only=True, effect_execution_authorization=False`; `ExecutionAuthorization` is non-granting; and mutation crosses into legal state only through typed validation plus an exact-subject, exact-state phase-local admission/gate.

### One compiler, two outputs

Every compile should be understood as producing two logically separate things:
1. a semantic product (canonical effects and their temporal consequences),
2. an audit product (observations, obligations, recoveries, failures, strictness signals).

Quirks materialization may still succeed while strict verdict fails.
Strictness is computed from the audit path, not from end-text similarity alone.

### Two projections, one legal core

- **legal_pit**: the governing legal state at date D.
- **editorial_display**: presentation conventions, including residue and editorial notes, when a jurisdiction publishes them.

Editorial display must never contaminate legal PIT semantics.

---

## 5. Phase ownership rules

### Source compilation is state-free

Elaboration and source compilation consume exact immutable source/surface
dependencies, not live replay state or a broad context bag. Every incumbent
state/context read receives one disposition:

| Disposition | Owner |
|---|---|
| immutable source/surface fact | exact proposition-specific compilation dependency |
| target existence, uniqueness, or occupancy | contextual requirement resolved by exact-prestate binding |
| context that could change action, payload, scope, or graph | withheld outcome or one bounded checked pre-plan refinement |
| oracle, rendering, product, or legacy convenience | diagnostic/projection or deletion |

No disposition lets source compilation mutate canonical state or treat a
source-order working tree as legal history.

Base construction is a separate proposition inside this boundary. Exact base
source roles and compartments elaborate into checked genesis or import; the
planner owns initial legal instants and waves. Genesis is not modeled as fake
amendment inserts into an empty predecessor.

### Transition applies; it does not reinterpret

Transition owns:
- exact slot mutation,
- atomic legal-negative consequences when a qualified action family owns
  them, plus structural placeholders for compatibility where still required,
- insertion order and family ordering,
- write receipts and mutation-boundary proof,
- structural invariants.

The separate history/timeline owner freezes legal versions and intervals; the
materialization owner selects and assembles one exact legal-PIT result.

Transition does **not** own:
- clause recovery,
- target guessing,
- omission meaning recovery,
- row matching,
- broad-to-narrow reinterpretation,
- or semantic rediscovery from weak legacy fields.

### Stage boundary = nominal computation boundary

Major propositions return their own closed outcome plus complete account under
an exact claim/producer, followed by a separate nominal check. Helpers stay
boring; `StageResult` and `PhaseResult` remain compatibility carriers, not the
target universal result type.

Current implementation center: `src/lawvm/core/phase_result.py`

---

## 6. Temporal constitution

### Time is first-class

The core semantic product is temporal.
A provision may have multiple versions with different:
- enacted dates,
- effective dates,
- expiry dates,
- applicability predicates,
- and provenance.

PIT is not a property of source order. It is a query over temporal state.

### Temporary amendments are overlays, not just flat replacements

A temporary amendment does not permanently replace the background branch.
It creates a **temporary governing overlay** over the non-temporary background state.

The history owner commits the background/overlay relation and the expiry
consequence as typed facts. At PIT date D, materialization selects those facts
and composes them under its declared snapshot algebra. If neither exists, the
slot is absent only when explicit lifecycle/negative-space history proves that
outcome; an empty candidate set alone proves nothing.

This is a semantic rule even where current code still approximates it through flat version lists.

### Expired temporary insertions return to prior occupancy

For a temporary insertion with no background occupant, expiry selects a
previously established negative region, `NoStateAtQuery`, or unavailable
background according to the closed history. It does not create permanent
negative state merely because an editorial display may retain a tombstone.

### Extension provenance must be preserved

When a later act extends the lifetime of a temporary effect, the compiler must preserve:
- the original temporary source,
- any later override acts,
- the final computed expiry,
- and the override chain as provenance.

Do not destructively overwrite lifecycle history and pretend only the final expiry ever existed.

---

## 7. Replay constitution

### Exact slot identity

Replay identity is based on exact slot identity:
- exact parent,
- exact kind,
- exact normalized label.

Separate from identity:
- ordered sibling family (`14a`, `14b`, `14c`),
- stem family (`14`, `14a`),
- presentation ranges (`14a–14c`).

Range folding is rendering. Identity is structural.

### Occupancy model

Every declared query locus has one checked disposition: positively occupied,
explicitly negative, unavailable, or contradicted in the exact context. A
missing positive-map entry does not create the negative disposition.

Legacy occupancy and projection surfaces may still describe **substantive**,
**tombstone**, and **scaffold** slots. `tombstone` means a retained
compatibility/publication representation, not the legal-negative-state owner.
Replace targets a checked positive occupant. Insert establishes a checked
assignment under its contract. Qualified repeal atomically removes that
occupant and creates an exact negative consequence; a later checked assignment
may close the address vacancy without reviving a closed incarnation.

The detailed owner is
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md).

### Small kernels, big generators

LawVM should bias toward rich candidate generation and small trusted checkers.
Trusted kernels should remain smaller than the total pipeline.
Typical kernels include:
- address validation,
- occupancy validation,
- tree invariants,
- temporal selection,
- lowering compatibility,
- evidence admissibility.

---

## 8. Evidence constitution

### Section claims before statute summaries

A statute can simultaneously contain:
- proved replay bug,
- proved source pathology,
- oracle defect,
- editorial non-commensurability,
- unresolved residue.

Section-level truth first, statute-level banner second.

### Not every bad fact is a positive proof

Three evidence tiers:
- **positive explanation** — direct source/oracle/replay proof,
- **replay demotion** — defeats replay attribution without proving another cause,
- **risk signal** — suspicious but insufficient alone.

Some facts prove. Some facts only defeat. The system must not collapse those.

### Coverage is observed minus claimed

“Uncovered body” means `observed - claimed`, not `observed - applied`.
That removes circular dependence on the executor.

Coverage analysis is pre-apply elaboration.
Post-apply coverage checks are audits, not the main recovery semantics.

### Non-commensurability is a first-class conclusion

Sometimes two artifacts should not be judged by direct equality.
Examples:
- editorial residue vs governing legal text,
- stale consolidated witness vs legal PIT,
- topology drift vs semantic contradiction.

This is not a hack. It is part of honest high-assurance comparison.

---

## 9. Source honesty

### Malformedness must remain explicit

Source artifacts are hostile and underspecified.
The compiler must not silently normalize away problems.

- omission markers stay first-class at surface time,
- broad-to-narrow rewrite is elaboration, not extraction,
- unresolved cases stay unresolved,
- source pathologies are classified, not suppressed.

### Tag, don’t delete

The scanner classifies tokens; it does not destroy semantically live spans.
When a span is filtered, a tagged sentinel should survive whenever the span may matter downstream.

Destructive deletion is allowed only for semantically dead material with high confidence.
Anything context-sensitive should survive into parsing or later checking.

---

## 10. Conformance

### Phase-staged, not end-text-only

The conformance corpus should pin at least:
- clause surface,
- payload surface,
- elaboration,
- source-compilation plan, source-unit outcomes, and whole-work program,
- effective-time plan, exact binding, admission, and checked transition,
- temporal behavior,
- replay/materialization,
- evidence behavior.

**The final materialized text must not be the only oracle.**

A de novo implementation should be able to pass the suite by reading only the assertions, not by archaeology into historical statutes.

### Boundary invariants must be explicit

Every major boundary should have named invariants and named error families.
Typical boundary classes:
- token / scanner boundary,
- clause surface boundary,
- payload surface boundary,
- elaboration boundary,
- source-unit/program boundary,
- planning/binding/admission boundary,
- transition boundary,
- timeline boundary,
- materialization boundary,
- evidence boundary.

The system should detect both:
- impossible states that are hard failures,
- suspicious states that remain explicit warnings or obligations.

---

## 11. The conditional claim

LawVM does not prove arbitrary legal truths.
It makes a conditional, certificate-backed claim:

> **Given source set S, profile P, and interpretation policy I, LawVM derives temporal state T and PIT answers Q by certificate set C, and these satisfy invariant set K.**

This is the strongest honest theorem for a legal state compiler.

Where:
- **S** may be incomplete, and incompleteness must be recorded,
- **P** governs which recoveries are permitted,
- **I** governs ambiguity resolution where a jurisdiction still permits it,
- **T** is the compiled temporal state,
- **Q** are queries over T,
- **C** is the epistemic certificate set,
- **K** is the boundary and runtime invariant set.

What LawVM cannot prove by itself:
- that the corpus is complete,
- that published XML perfectly reflects drafter intent,
- that a consolidated oracle is authoritative,
- or that doctrinal interpretation beyond text-state is correct.

---

## 12. Migration rules

### One semantic owner per family

For any amendment family:
- old code may survive as adapter,
- but old and new code must not both own the same semantic decision for long.

### Migration order

1. finish payload/elaboration boundaries for active families,
2. remove corresponding apply-time rediscovery,
3. emit typed observations and obligations at the stage that first knows them,
4. move section evidence to section-first claim resolution,
5. migrate supplement-heavy clause families into typed clause surfaces,
6. tighten temporal and runtime kernels,
7. converge toward canonical effect authority.

### Current vs target must stay distinguishable

The constitution may lead the code, but it must not silently pretend that target-state constructs are already fully implemented.
Where current implementation and target architecture differ, that difference should be explicit.

---

## 13. The thirteen rules

1. LawVM is a compiler for hostile legal deltas, not a best-effort parser.
2. LawVM computes the legal text-state layer, not the full normative layer.
3. Clause surface, payload surface, checked source-compilation program, and
   exact admitted transition are hard waists.
4. The semantic center is the canonical effect layer; replay trees and displays are derived views.
5. Quirks materialization and strict verdict are orthogonal outputs.
6. Source compilation does not read mutable legal state; exact-state target
   facts belong to binding, while graph-changing context is withheld or enters
   one bounded non-mutating pre-plan refinement.
7. Transition applies; it does not reinterpret.
8. Temporary effects are overlays; expired temporary inserts return to prior occupancy.
9. Exact slot identity governs replay occupancy and addressability.
10. Every phase emits facts; facts feed evidence.
11. Section claims come before statute summaries.
12. Conformance is phase-staged, and source malformedness must remain explicit.
13. LawVM’s claim is conditional: given S, P, I, derive T and Q by C satisfying K.
