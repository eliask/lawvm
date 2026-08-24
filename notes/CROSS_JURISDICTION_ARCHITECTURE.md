> **Status (2026-08-24):** Current. Kind: Normative. Authority: portable,
> parameterized, and frontend-local ownership split. Owner: LawVM semantic
> architecture. Review base:
> `d9fff42d94a61c2b99ad43e566f29bef5f7b8a99`. Successor: none.

# Cross-Jurisdiction Architecture

Status: living spec, intentionally partial.
Kind: normative.

Purpose:

- define what should stay portable in LawVM
- define what should be shared but parameterized
- define what should stay jurisdiction-local

Main design rule:

- Finland is the stress test for the frontend boundary, not the template for
  the global kernel

If a Finland fix requires teaching the portable kernel about Finnish clause
words, sparse omission payloads, Finlex XML quirks, or row-name morphology, the
boundary is wrong.

## 1. Three-Zone Split

LawVM should use three zones, not a simple shared/local binary.

### 1.1 Portable kernel

This should remain jurisdiction-agnostic.

It owns:

- core legal-address and tree model
- canonical op vocabulary
- replay execution semantics
- timeline/version semantics
- serving timeline/materialization semantics once their positive and negative
  occurrence shapes are proven shared
- structural invariants
- generic replay/product observations
- generic evidence bundle shape

### 1.2 Shared but parameterized layer

This is shared code driven by per-jurisdiction declaration, not hardcoded
Finland logic.

It owns:

- provision-family registry
- sibling ordering policy
- collision policy
- placeholder rendering policy
- address-normalization hooks
- generic evidence aggregation over jurisdiction-produced observations

### 1.3 Jurisdiction plugin

This remains local.

It owns:

- source acquisition and corrections
- raw ingestion peculiarities
- surface syntax frontend
- payload-shape extraction
- typed elaboration
- source-pathology production
- oracle/topology/source audit producers
- lowering from elaborated meaning to canonical ops
- candidate-neutral compiler-source requirements, candidate enumeration and
  qualification policy, selected-set assembly, and exact selected-source reads
  until a second maintained frontend proves a shared shape
- exact base-source roles and compartments, source-to-legal elaboration,
  enactment-genesis/imported-snapshot computation, and base-origin accounting
  until a second maintained frontend proves a shared shape
- source-compilation planning, proposition-specific source-unit computations,
  and frontend-local whole-work program assembly until a second maintained
  frontend proves a shared shape
- exact permanent-repeal negative consequences, address-vacancy event
  lifecycle, and their checkers until a second maintained frontend proves the
  same topology and identity relations
- U.S. underlying-Act subjects, codification/classification candidate policy,
  relation computation/checking, and Code-expression projection until a UK
  revised-expression probe proves the same source/expression proposition

## 2. Portable Contracts

Compiler-source selection remains frontend-local at first. Its requirement
vocabulary, source-function assessments, universe qualification, and
cross-language/source relations are specified for the Finland vertical in
[LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md](LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md).
Core promotion waits for a materially different frontend; no shared source-use
ontology is inferred from Finland alone.

Legal negative state likewise begins frontend-local. The first product is the
exact address-locus consequence defined by
[LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md](LAWVM_LEGAL_NEGATIVE_STATE_PROGRAM.md),
not a shared tombstone abstraction. Core promotion waits for a second real
frontend and a proven common topology/identity relation; incumbent timeline
and materialization primitives remain shared consumers of qualified inputs.

Legal topology likewise begins with frontend-local source-to-legal rules and
compartment profiles. The maintained owner is
[LAWVM_LEGAL_TOPOLOGY_PROGRAM.md](LAWVM_LEGAL_TOPOLOGY_PROGRAM.md): a portable
shape may eventually include ordered loci, checked topology consequences, and
topology-consuming assembly, but Finland wrapper vocabulary, attachment
classification, legal-order rules, and first-family eligibility remain local.
A second frontend must prove the same proposition rather than merely import
the Finland carriers.

Legal-expression relations also begin frontend-local. For U.S. non-positive-
law titles, underlying-Act legal state remains distinct from editorial Code
expression; classification is neither structural `MOVE` nor target identity.
The U.S. relation programme is
[US_NONPOSITIVE_TITLES.md](../jurisdictions/us/spec/US_NONPOSITIVE_TITLES.md#8-maintained-source-law-and-code-expression-contract).
Do not create a Core relation registry or universal graph from that first
implementation. A UK official-revised-expression witness must prove the same
source/target, candidate-terminal, identity, checker, and non-backflow laws
before even a small portable relation nucleus is promoted.

The portable kernel should only accept checked whole-work programs plus their
exact accounts at the effective-time planning handoff. The frontend-local
source-compilation boundary is specified in
[LAWVM_SOURCE_COMPILATION_PROGRAM.md](LAWVM_SOURCE_COMPILATION_PROGRAM.md).
This does not define one portable program type: an exact frontend adapter owns
the handoff until a second maintained frontend proves a shared proposition.
The same restraint applies to base origin. The two-mode proposition and
conservation laws are specified in
[LAWVM_BASE_ORIGIN_PROGRAM.md](LAWVM_BASE_ORIGIN_PROGRAM.md), but Finland
source roles, compartment policy, and genesis grammar remain local until a
materially different frontend proves the common boundary.

Each compiled operation occurrence must already determine:

- action
- a closed source target claim and finite contextual-binding requirements
- target family
- payload or tombstone semantics
- source temporal/applicability claims where the source determines them
- provenance/adjudication tags for non-literal recovery

`HistoryPlan` determines legal effective-time membership and precedence and
commits the conservative finite planning envelope. The exact-prestate binder
determines the current target within that envelope. Neither proposition may
change the compiled action, payload, or source scope. Detailed owners:
[LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md](LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md)
and
[LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md](LAWVM_BINDING_ADMISSION_TRANSITION_PROGRAM.md).

It must not still carry unresolved meaning like:

- probably this subsection
- broad section target unless rows found later
- free-text hints the kernel must interpret

## 2.1 Manual And LLM Compilation Claims

Some jurisdictions expose public source surfaces that are not sufficient for a
fully deterministic frontend to recover every amendment instruction. Others may
start from scanned paper where the first machine-readable text is itself a
derived witness.

LawVM may use humans, LLMs, OCR systems, or external editorial tools in these
cases, but only as governed claim producers. They do not become replay
executors.

The portable shape is:

- source reconstruction claims for scan/PDF/OCR-to-XML work
- semantic compilation claims for hard amendment interpretation
- deterministic validation of those claims
- validated program occurrences or typed findings as the only inputs to
  planning/binding/admission

The kernel must still receive a checked program with closed source-derived
operation claims. A manual or LLM claim that has not validated into that
program remains evidence, not legal state.

Replay and benchmark surfaces must distinguish deterministic source-only
replay from replay using validated manual claims or reconstructed source. A
score that used manual claims is useful, but it is a different authority regime
from source-only replay.

## 3. Finland Implication

For Finland, complexity should move leftward:

- typed clause AST
- typed payload IR
- typed elaboration

and not downward into:

- replay kernel
- timeline engine
- product materialization

This is why `payload_normalize.py` being complicated is not itself a smell.
It only becomes a smell when unresolved ambiguity leaks through into replay.

## 4. Evidence Implication

Evidence bundle schema should be shared.
Observation producers should stay local.

That means:

- proof tiers and claim families can be cross-jurisdiction
- section/source/pathology observations are often jurisdiction-specific

## 5. Current Near-Term LawVM Direction

The best near-term use of this split is:

- keep Finland-specific sparse subsection, row-table, and source-pathology
  logic, base-source roles, compartment classification, and enactment-genesis
  elaboration local
- keep canonical op vocabulary, effective-time planning shapes, timeline
  semantics, and replay invariants portable only where more than one frontend
  proves the same proposition
- introduce more typed interfaces between those layers instead of letting
  local heuristics leak into shared execution

## 6. UK / New Zealand Commonality

The UK and New Zealand are both Westminster, common-law jurisdictions, which
invites a premature "shared common-law layer". That layer is not justified yet.
The two frontends are operationally divergent at exactly the place that matters
for replay:

- UK reconstructs amendments primarily from an effects feed (typed effects plus
  extent, commencement, and a version graph).
- NZ reconstructs amendments from official-XML history notes plus the
  amending-act `<amend>` payload nodes the history notes point at.

Those are different witness shapes that resolve to different claim-production
code. A shared "common-law amendment model" would have to abstract over feed-vs
-history-note acquisition before either frontend is mature, so it stays local
for now.

What is actually shared, and should stay shared, is the discipline, not the
acquisition code:

- comparison normalization (`comparison_normalization`) for oracle-vs-candidate
  text equality;
- the source-version-window selection that pins which archived version is the
  before/after oracle, so `/latest` never becomes replay identity;
- the object grammar both frontends are typed against:
  `witness -> claim -> authorization -> proof -> materialization -> agreement
  -> residual`;
- the dry-run-before-replay discipline: emit a candidate after-tree and confirm
  it against the archived oracle before any actual mutation is authorized. NZ is
  currently dry-run-only under this rule; actual replay stays blocked
  (`nz_replay_canonical_effects_not_implemented`) until dry-run proof exists per
  family.

So the commonality is the portable kernel/contracts and the epistemic pipeline
above, not a Westminster-specific shared layer. If a future shared layer earns
its place, it should be driven by per-jurisdiction declaration in zone 1.2, not
by hardcoding either UK or NZ acquisition shape.
