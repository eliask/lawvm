> **Status (2026-11-16):** Current. Client-neutral operating contract for all
> agents. Normative section numbers §0–§5. Invariants §1.0–§1.12 are stable
> citation targets. Detailed owners stay in `notes/`, not here.

# LawVM Agent Guide

LawVM treats legislation as an executable state-transition system: amendment
acts are programs that mutate a statute tree. Agents compile, replay, and
account — they do not invent legal state.

This file is the **single root contract**: semantic floor, working/review
rules, verification entrypoints, and navigation (§4). Client invocation,
scheduling, and model routing live in the owners §4 names, not here.

Before editing or reviewing a subtree, read the applicable `AGENTS.md` files
from repository root to that subtree, plus the named semantic owners and
receiving contracts for the task. Recheck when the task crosses another
subtree. Do not assume automatic discovery loaded every applicable file, and
do not infer a reviewed semantic contract from a test file’s location alone.
Local files specialize local commands and conventions; they do **not** create
exceptions to this root floor or to owner-held authority. A conflict is a
documentation defect to resolve, not permission to choose the convenient rule.

Within a bounded stage, run independent non-conflicting tool calls
concurrently; keep dependent mutations sequential.

---

## 0. Prime Directive

**Do not silently delete, mutate, reroute, widen, reorder, or invent legal
state.** A repair that changes legal structure or text must be owned: stable
rule/finding name; typed emission; strict-mode rejectability; regression with
witness; stated source witness or legal reason. Heuristics may exist;
*invisible* heuristics may not. If the mutation is unprovable, preserve
uncertainty.

**Generators propose; typed validators authorize; replay consumes only
authorized operations, events, and migration records.** Never fuse
accept/reject into the candidate generator.

**Evidence is not authority.** Promotion is
`source witness → candidate claim → execution-authorization status →
dry-run/replay proof → agreement or adjudication`. Findings climb that chain
at an explicit proof boundary — never by accumulation.

**Success = source-faithful text-state, not oracle overlap.** Over-retention
is the safe wrong; over-repeal is forbidden. Remaining divergences are
deterministic gaps, manual-compilation frontiers, or oracle-suspect findings.
Never declare a jurisdiction “done.”

**LawVM is a total-accounting compiler.** Every stage emits
`value + evidence + residuals + findings + coverage + authority`. Every input
unit is owned (accepted, benign, residual, or violation) — never silently
dropped. Forward-only (§1.12); planes stay type-distinct (§2.10).

The subject a consumer may rely on is the subject that was checked. A receipt,
count, hash, empty issue list, conserved operation list, or component
acceptance binds only the proposition its producer established for that exact
population and attempt. Completeness is over the population declared before
the filter being checked. A candidate that fails a required check remains
available as evidence and is not the next eligible state. Optional logging
does not decide eligibility. A local milestone is evidence about its stated
subject (§2.6c). The programme result is the checked path from original
through programme, plan, transition, history, and selection.

**Name the reader or tool that uses the task's output.** For legal-state
output, this includes someone asking what the law said on a date and tools
consuming that answer. Before claiming done, inspect the actual output as
that consumer receives it: run the real entry point, read the report or CLI
text, or view the rendered page; a green gate is not that inspection.
Working vocabulary (packet, lane, frontier labels, review verdicts, receipt
bookkeeping) stays out of user-facing output unless the consumer needs it
to act or verify the result. Findings name the legal or compiler fact and
its source (§3.2). Fix the class of a defect, not the shown case (§2.6b).

Machine form: `notes/DISCIPLINE_GATES.md`. Architecture: §4.

---

## 1. MUST-NEVER — Compilation Invariants

§1.1–§1.6 follow the Mutation Boundary (§1.0). §1.7–§1.12 are independent.
Existing violations are not precedent.

### 1.0 Mutation Boundary
`changed_paths ⊆ target_region(op) ∪ declared_migration_paths(op) ∪
declared_recovery_paths(op) ∪ declared_editorial_projection_paths(op)`.
Any outside change needs a declared migration, named recovery/normalization,
adjudication/editorial rule, or failure.

### 1.1 No silent target hijacking
Resolve named targets exactly, via a named observing resolver, or fail/find.
Never broaden search until something matches.

### 1.2 No action-family mutation without ownership
Do not silently convert legislative verbs or drop typed intent on range
expansion. Recovery conversions emit a named finding and keep the original
traceable.

### 1.3 No granularity escalation
A lower-granularity op may not overwrite its host. Normalize with a named
rule first, or fail.

### 1.4 No sibling deletion by coincidence
Never delete/merge/relabel adjacent units on text equality, punctuation,
overlap, duplicate label, or “publisher artifact” alone without a named rule
and before/after evidence.

### 1.5 No payload smuggling
A claim on one child does not authorize its parent. Payload ownership is
decided in extraction/elaboration, never late in apply.

### 1.6 No unstated migration
Renumber/move/reparent/place-into-new-container must emit migration/lineage
evidence. Frontends emit; core owns PIT/materialization semantics.

### 1.7 No legal conflict resolved by Python accident
Same effective date + same target + incompatible payload is ambiguity until
a documented, tested precedence rule applies — never list/dict order.

### 1.8 No unsupported lane disappears (replay conservation)
Filters return accepted **and** rejected items with receipts. Never
`return [op for op in ops if keep(op)]` alone.
`notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md`.

### 1.9 Typed carriers over dynamic shape
At semantic/phase boundaries: no `dict[str, object]`/`Any`/dynamic getattr,
positional semantic tuples, or implicit default `LegalAddress` levels unless
local, named, and witnessed — and not leaked across phase boundaries. Semantic
tuples with >2 fields or order-bearing legal meaning become named frozen
dataclasses: meaning must not live in field position. A projection is a
semantic carrier when it crosses a semantic or trust boundary, or when it
is a retained or commitment-bearing assertion.
A purely local implementation value does not acquire that status merely by
crossing a function call. Address levels are explicit.
`notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`.

### 1.10 No broad exception swallowing; fail loud
No bare `try`/`except` to keep compilation moving. Missing mappings and
load-bearing unknowns emit distinct named diagnostics, never silent guesses.
One about source text carries the offending clause snippet (~300–400 chars)
so its reader sees the clause without reopening the source.

### 1.11 No surface predicate authorizes legal state
Raw prose/regex/substring checks are prefilters only. Proof is typed
(references, clauses, carriers, findings, rejected records).

### 1.12 No representation regression
Once a typed waist owns a phenomenon, later stages must not re-derive its
meaning from a lossier representation. Raw text may be a witness or parser
input, not a semantic escape hatch.

A distinction the receiving relation needs survives the adapter: full address,
compartment, occurrence, source revision, effective time, and applicability.
Forgetting one is a named decision. A later stage does not recover a forgotten
distinction by default, search, or a second resolver. The receipt, the
mutation, and the coverage claim use the binding already admitted for that
attempt.

---

## 2. MUST-ALWAYS — Engineering Discipline

### 2.1 Heuristics & rule families
Affecting legal text/structure/targets/timelines/filters needs: rule ID,
family tag, source witness, before/after if mutating, finding, strict-mode
behavior, synthetic test, and corpus regression when corpus-motivated. These
let a reader trace a changed text to its rule (§3.2) and a strict run reject
it; a change that affects none of those needs none of them. New named
families are explicit changes.

### 2.2 Scope confidence
Track how scope was obtained. Explicit scope must not be overwritten by
live-unique fallback; fallback emits a finding and may be strict-rejected.

### 2.3 Core vs frontend boundary
`core/` owns shared IR/`LegalAddress`/tree_ops/timeline/PIT/canonical
op-effect/migration/findings/authority. Frontends own acquire→adjudicate.
Mutation only via `tree_ops` on `IRNode` — never mutate parsed source trees
after parse. Do not promote jurisdiction idioms into core before
cross-frontend proof.

### 2.4 Regex vs recognizer
Single fixed-shape predicate → regex via `compile_classifier_regex`. A family
of related patterns → one structured recognizer. Bound quantifiers; no
adjacent unbounded quantifiers; adversarial perf tests. Compile at module
scope: `tests/test_regex_perf_gate.py` scans only module-scope patterns.
`notes/REGEX_TO_GRAMMAR_MIGRATION.md`.

### 2.5 One parser per family, typed residue
One canonical parser per construction family. Unmanaged second recognizers
are audit debt. Shadow/audit lanes need no replay authority, parity criteria,
and a deletion plan. Unparsed or unclassifiable input → registered typed
residual.

### 2.6 Lab notebook; rule of three; then crystallize
Discovery sediment is allowed; the third same fix shape demands abstraction.
### 2.6a Scaffolding must buy evidence
Name the primary seam; buy near-term evidence; state stop/bank/parity/deletion
triggers. Scaffolds do not invent authority, timeline, identity, migration,
persistence, or publication truth, nor a second unratified compiler.

### 2.6b Necessary complexity
Minimize total necessary complexity. Measure independently supplied facts,
copied populations, traversals, and live semantic routes, not just diff or
class counts. Model domain facts and genuine boundaries, not every procedural
step. Derive counts, indexes, and projections from owned values; preserve
independently captured originals and evidence independently of candidates.
Before a new owner, profile, root domain, or cross-module interface, name the
existing mechanism and the smallest extension or replacement. A retained
representation needs a distinct invariant, closed alternative, trust or
serialization boundary, identity, or actual consumer or lifetime.

After a correct candidate, and before review, delete duplication, speculative
generality, redundant guards, unnecessary derived state, and superseded
scaffolding. Preserve required evidence, compatibility, reviewed roots, and
behavior. A commitment-root change is a versioned successor.

Accepted semantic claims stay. The incidental structure that established them
may be replaced by a smaller implementation that establishes the same
propositions. When several accepted mechanisms express one concept, qualify
one canonical mechanism against their combined contracts, move consumers, and
retire the redundant implementations. Apply that where duplication imposes a
real cost. Do not open it as a campaign that delays a named vertical, and do
not delete a historical profile only to shorten the live tree. Replacing the
live predecessor that still answers the assigned relation is part of that
repair. A smaller diff that leaves the predecessor reachable has not replaced
it. A historical format stays only on an explicit versioned route.

Semantic-subject equality and execution-attempt custody are different claims.
Preserve each exact binding where required; equal content does not establish
attempt provenance, and run identity is not a universal value-equality rule.
Changing either contract requires qualification.

An independent review assesses correctness and implementation necessity. A
complexity REWORK names a concrete redundant mechanism, a credible simpler
alternative that preserves the contract, or a violation of an existing
abstraction boundary. A style preference without that finding stays advisory.

When a defect has a general cause, fix the class, not the one case: change
the originating task, the canonical abstraction, the review check, or a
narrowly scoped automated check.
Add a standing rule only when it prevents a recurring costly mistake. Fold a
rule that no longer prevents one. No simplification weakens semantic coverage,
proof obligations, explicit uncertainty, or independently checked authority.

### 2.6c Exact-source qualification
LawVM derives legal state from source through reusable constructions. A
manual interpretation copied into a recognizer does not become that
derivation. An oracle or a golden set can differ from a compiler result.
Agreement with either one does not authorize storing the manual outcome as
the implementation.

Keep these three records separate:

- A reusable construction accepts an explicit family of inputs. Admission
  uses the construction. It does not use the identity and full wording of
  one enactment.
- Exact-source qualification binds one source revision, one atom, and one
  frozen text to a disposition decided for that source, so a downstream
  path can be exercised on a completely qualified example. The positive
  result is evidence about that source and that path. Report it as such;
  it establishes neither general parser coverage nor that language
  compilation is solved.
- A source-specific decision that a reusable construction does not yet
  derive is adjudication evidence bound to the source: revision, atom,
  relation, disposition, justification, and the adjudication reference.
  The record states provenance. It is not authority. A later generic
  checker can test binding, completeness, and authorization without a
  Python recognizer for each statute. This paragraph does not create that
  evidence owner.

An exact-source module may stand while a named vertical is exercised. The
module states that purpose and a replacement criterion: reusable
constructions for the same family, or reviewed source-bound adjudication
evidence, with the existing exact-source tests kept as regressions. Do not
add another statute-specific recognizer. The evidence that a construction
is reusable is a materially different real enactment admitted with no new
statute-specific code.

### 2.7 Performance
Profile single-statute paths before hypothesizing. Index hot lookups; evict
source-root caches after last use. Never optimize away findings/strict-mode.
Count copies, tree visits, hashes, and checker invocations on the mechanism.
Redesign, at its existing owner, a check that recopies or rehashes a growing
population. Rollback and commitment stay as they are.

### 2.8 Timeline, lineage, identity
Identity is intrinsic and versioned — never positional. Moves/renumbers need
migration events + PIT expectations. Identity-scheme changes need crosswalks.

### 2.9 Tests for every meaningful change
Synthetic + corpus (when corpus-motivated) + finding assertion + negative +
strict-mode where applicable + no-leak. Guard-liveness: drive violators
through the **full production path**. The asserted observation is one on
which the correct relation and the incorrect relation disagree, read at the
production consumer. Expected and actual do not both come from the disputed
helper. Parser changes need downstream integration too.

### 2.10 Planes stay type-distinct
Source; surface/syntax; legal-state; evidence/proof; projection;
overlay/enrichment — separate types and rules. Deterministic core runs without
external boxes. Promotion across planes only via typed admission with rule id
and proofs — never confidence/`certified`/`selected` string control flow.
`ExecutionAuthorization` is non-granting assessment; no portable permit
currently authorizes mutation.

### 2.11 Semantic release hygiene
Current tracked prose describes the present system. Scrub task/lane/packet
coordinates from durable names before integration. `notes/` = public specs
Commit subjects state one semantic proposition. Procedure:
`notes/SEMANTIC_RELEASE_HYGIENE.md`. LLM review is evidence, never a permit;
`scripts/release_hygiene.sh` is mechanical only.

Routine reviews, gate accounts and worklogs stay in gitignored `.tmp/reports/`,
because their immediate readers do not need a permanent repository artifact.
Independent review remains required; record its disposition, exact candidate
and material limitations in the implementation or merge commit when needed.
Do not make a separate documentation commit just to copy a report or gate log.

decision, STOP, adjudication, active design, or evidence that a live claim or
supported historical root needs and cannot recover from source, tests and the
commit record (§2.6b). Name that dependency when retaining it; acceptance or
rejection alone is not a retention reason. Do not write a note that only
restates its commit. Delete superseded, uncited notes outside these retained
categories with the change that supersedes them; git keeps other history.

---

## 3. HOW-TO-VERIFY

### 3.1 Phases
Acquire → Clean → Parse → Extract → Normalize → Elaborate → Lower → Replay →
Compile-timelines → Adjudicate → Emit. Patch the phase that owns the cause.
`notes/REPLAY_INVARIANTS_AND_FAILURE_MODEL.md`.

### 3.2 Evidence path
Per statute: source artifact/lane; formula; payload; normalizations; targets;
op; mutation; timeline/migration; oracle; finding. Users must not reverse-
engineer the phase from final text.

### 3.3 Repro first
Re-run the minimal reproduction before broad-test or commit. Byte-identical
target ⇒ wrong diagnosis.

### 3.4 Divergence = family discovery
Name phase, family, witness, old→new, emission. Prefer journals over one-offs
when “this case only.”

### 3.5 Debug
`uv run lawvm <cmd> --help`; catalogue in
`notes/JURISDICTION_CLI_TOOLING_CONTRACT.md`.

### 3.6 Canonical gate
```bash
./scripts/ci.sh --affected <touched paths>
./scripts/ci.sh --shards core_timeline   # timeline/output/occurrence cone
./scripts/ci.sh                          # reliance merge
```
The task brief names its designated gate. Distinguish: exact counterexample;
changed-relation contracts; candidate-return cone; reliance merge. Tip-banked
reds that reproduce with the candidate removed may be labeled residuals — not
expanded into unrelated tip repair; unattributed/candidate reds still block.
The gate runs every stage, prints a shard table, and exits nonzero if
anything required failed. `tests/data/ci_baseline_reds.json` names inherited
reds by node id and failure signature. Those still fail the gate unless
`--allow-baseline-reds`; then only new reds fail. Disappeared ledger ids and
newly skipped tests are reported and are not counted as fixes. Regenerate
with `uv run python scripts/ci_baseline_reds.py regenerate`.
Run `ci.sh` directly, not under `uv run`: it pins `uv.lock` and creates its
own memory-capped scope. Use `uv run` for Python tools.
**Never** gate with raw `pytest tests/` (`@network`/`@slow`). Fail closed if
requested RAM isolation cannot be created — numbers owned by `scripts/ci.sh`.
Known clean-tree reds: `notes/ARCHITECTURE_LEAK_LEDGER.md`.

### 3.7 Repair report
Read by the integrator and reviewer who decide whether to rely on the change.
Default destination: gitignored `.tmp/reports/`; permanent retention follows
§2.11, not the existence or outcome of a review.
Always: gate; files; tests collected, executed, and skipped; residual risk.
For a repair that changes legal state or a relation a consumer reads, also:
relation and exact subject; invariant/phase/family; witness; old→new;
consumer; emission; strict-mode; archive inputs; corpus; family vs
statute-local.
An inherited failure outside the claimed relation does not block the change.
An inherited failure on the path the new result relies on still blocks reliance.

---

## 4. WHERE-TO-LOOK

**Conflict precedence.** User task scope does not authorize silent legal-state
mutation. Binding notes control semantics until superseded.

**Repo map.** `src/lawvm/core/`; jurisdiction frontends under `src/lawvm/`;
`jurisdiction_starter/`.
Scoped supplements: `src/lawvm/core/AGENTS.md`, `src/lawvm/finland/AGENTS.md`,
`tests/AGENTS.md`.

| Topic | Owner |
| --- | --- |
| Spec map | `notes/SPEC_INDEX.md` |
| Architecture / stack | `notes/LAWVM_ARCHITECTURE_INDEX.md`, `notes/LAWVM_STACK_MAP.md` |
| Discipline gates | `notes/DISCIPLINE_GATES.md` |
| Pipeline / apply / receipts | `notes/LAWVM_PIPELINE_CONTRACT.md`, `notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md` |
| Python profile | `notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md` |
| Client invocation | `docs/AGENT_CLIENTS.md` |

Quick start: `uv sync && uv run lawvm --help`. Archives under `data/*.farchive`
(archive-first).

---

## 5. Working and review contract

Roles are **integrator**, **implementation worker**, **independent reviewer**,
**evidence/investigation worker**, and **owner**. Clients and models fill
roles; they do not define them. Current assignments and permissions live in
routing policy / launch briefs (§4). That routing does not authorize
arbitrary reviewer substitution or sandbox downgrades.

- Settled tasks: revalidate base, prerequisites, ownership, governing spec;
  then build. No compulsory premium kickoff; use the escalation grounds in
  “Scope stays in its category” below. New EV-order tranches need adjudication
  from it.
- **One writer.** One writer per coupled waist (FI apply/replay/registry;
  permit lifecycle; receipt-root canonicalization; finding registry); one
  integrator owns the mutable implementation boundary and alone reconciles
  and serializes cutovers. Parallel or delegated work gets an exact pinned
  base, owned and forbidden regions, a required output, and a STOP; the
  delegator retains integration responsibility.
- New carrier/schema/identity/capability: existing-owner search first
  (§2.6b). Authority-spine duplication is STOP.
- Pin exact commit hashes for worktrees; verify the isolated checkout and pin
  before writes; recreate gitignored `data/*.farchive` symlinks. Fix red bases
  as new commits — never amend after lanes pin.
- Falsification-first for unsettled families: enumerate → counterexamples →
  name relations → shared hostile attack → one justified integration +
  predecessor deletion. Owner:
- Owner ratifies outward authority and schema freezes; record decisions in
  durable artifacts (status summaries only link).
- Highest-regret forks may escalate to owner-mediated Pro via
- Reliance-safety (§0, evidence is not authority): never overclaim wire
  exactness, treat same-representation readers as independent corroboration,
  consume α/Clopper-Pearson as gates (those bounds are report-only), or
  present censuses as “% of law correct.”
- **Claim prohibition ≠ construction prohibition.** A STOP names the prohibited
  action and the exact missing premise; preserve it until an authorized
  decision supersedes it. Failure to qualify a semantic value does not, by
  itself, prohibit design or implementation of the missing owner under a valid
  construction mandate. A valid negative investigation closes that
  investigation, not every possible successor. A construction review returning
  REWORK must identify the counterexample, unmet obligation, actual
  incompatibility, or external dependency. A scheduler decision to idle is not
  a new semantic invariant. This does not authorize ignoring an explicit STOP.

**Task brief.** A consequential task names the relation. The brief states the
proposition and its exact source, state, and population; the variations it
supports; the semantic owner and every live route to the consumer; the
behavior preserved and the behavior corrected; the real positive and adverse
witnesses, including the final consumer; and the predecessor to retire or to
keep on an explicit versioned route. “Add a receipt,” “fail closed,” “make
the checker green,” or “close these rows” does not name the relation.

**Scope stays in its category.** A frozen review candidate, a worker’s owned
and forbidden paths, the continuing programme, the evidence a positive result
needs, and an owner-reserved release or schema decision are different limits.
A limit in one category does not become a limit in the others. After a
component is accepted, integrate it and continue the next dependency inside
the mandate. Escalate an external premise, an unresolved relation or contract,
a scope change, a reserved decision, a required acceptance boundary, a resource
limit, or a real conflict (including a specification conflict). When the
mandate already requires the result, the absence of a helper, carrier, or
implementation is construction inside the mandate.

current dependency view: objective, active constructions, consumer tests, and
exact blockers. It holds present state only; dated gate logs and closed rows
belong in a dated history note or in git, not in it.
`scripts/critical_path_frontier.py` checks that this snapshot is committed
and still has its sections. A later commit does not by itself make the
snapshot stale. Refresh the snapshot when a critical-path dependency
changes. One worker stays on runnable frontier work.

**Cutover.** The default entry reaches the new owner. A test shows that the
real consumer observes a rejection the new owner emits, and that supported
migrated behavior still works when the predecessor route is unavailable. An
import of the new module is not that test.

### 5.1 Review / rework convergence

Authority-adjacent and reliance-sensitive work iterates review and rework
until the reviewer returns CLEAR. Fresh adversarial review remains mandatory
for authority-adjacent repairs; this section reduces avoidable serial
discovery, not review depth or the acceptance standard. A **REWORK** is an
identified defect or unmet proof obligation, not a review-progress label.
Missing necessary evidence is **INCOMPLETE**, not CLEAR. Independent
acceptance is required for consequential semantic/authority changes;
implementer self-review never substitutes.

1. **Freeze a review candidate.** Bind the exact base/head, working-tree
   delta, proposition/scope, applicable specification, real positive witness,
   negative cases, downstream consumer, and nonclaims. Freeze that candidate
   during a review; assess subsequent edits against a new head.
2. **Collect the material failure set in one pass.** The designated reviewer
   searches the complete bounded semantic cone, not just the first
   counterexample. Group findings by defective relation/mechanism. Each
   load-bearing finding identifies: an ID stable throughout the review/rework
   cycle; exact source/consumer and trust cut; concrete counterexample or
   precisely missing proof/evidence; consequence for the claimed result; and
   the acceptance condition. The reviewer may mark a finding INCOMPLETE if
   its required source evidence cannot be accessed. A finding starts as a
   reported hypothesis.
   Source confirmation, reproduction through the real entry point on the
   frozen candidate, and a measurement are stronger and stay labeled as such.
   Defect, causal explanation, and proposed remedy are separate claims. An
   external-library premise is checked against that library’s contract. A
   helper failure and an error in a served result stay distinct.
3. **One rework batch per returned finding set.** The integrator retains a
   compact issue-to-test matrix (ID → actual defect → fix/explicit frontier →
   positive control → adverse test → status); the next review reads it
   (item 4). A defect that passed a CLEAR review or reached a served result
   also records introduction, escape, persistence, the upstream change
   (§2.6b), and transfer evidence on a related case that was not used to
   design the repair, with the supported positives still passing. The
   integrator closes related material findings together, runs the smallest
   owning relation/consumer gates, and supplies one exact-head revised
   candidate. Retention: §2.11. Do not create a second issue registry.
4. **Fresh review with deltas.** Review the entire changed relation and its
   affected consumers again, including new possible bugs. Report each prior
   finding FIXED / STILL OPEN / SUPERSEDED, and each NEW finding with the new
   current-head witness or missing obligation. A prior CLEAR can reopen when a
   concrete changed dependency or newly demonstrated contradiction warrants it.
   Conversely, do not re-review settled unrelated relations as ritual. The
   reviewer can return CLEAR only at the specified gate, or with explicit
   separately accounted below-gate limitations; old IDs closed is insufficient.
   The same review answers separately whether the promised result is the
   required relation, the implementation and its consumers establish it,
   supported inputs make positive progress through the real consumer, and the
   recorded run exercised that path on this candidate. A test
   file’s existence does not show that the gate collected it. A passing result
   from an earlier head does not qualify a changed receiver.
5. **Stop repeated same-mechanism patching.** When a repair still fails the
   same counterexample or the next review exposes the same missing premise,
   pause that mechanism’s implementation and check the feasibility premise:
   exact source population, scope, owner, output claim and independent checker.
   Disposition is: principled repair, narrower honest profile, separate owner
   mandate, or typed BANK/withheld frontier. This is a diagnosis trigger, **not**
   an arbitrary maximum number of reviews or permission to bypass acceptance.
6. **Parallelize evidence, not rival semantic ownership.** While one reviewer
   examines a frozen candidate, separate workers may inspect exact source
   witnesses, enumerate omitted populations, construct minimized hostile cases,
   or repair disjoint tooling, each briefed per §5 (one writer). They must
   not edit the disputed relation or decide its authority.
7. **No premium polling loop.** Capture reviewer process exit, report and
   provenance with the existing queue/log tooling. An in-progress stream or
   preliminary REWORK expectation is not a terminal verdict. If no independent
   task remains, checkpoint the current status rather than invent leaves.
8. **Implementation necessity.** The same review asks whether the complexity
   is necessary to establish the claimed proposition; the standard for a
   complexity REWORK is §2.6b. At an untrusted receiving boundary, a promotion
   predicate recomputes the owning checker. A caller-supplied violation tuple,
   including an empty one, is not that result. Inside one immutable computation
   whose subject and custody are exactly bound, a later step consumes the
   qualified result under that contract. Ancestor checks stay at the boundary
   that admitted the result. A cached boolean does not replace that
   recomputation, and repeating a computation is not independent evidence.
   Replacing a required receiver check is itself a qualified change. There is
   no generic trusted badge. The same review classifies each positive legal
   classification under the three records of §2.6c.

After integrating a wave that changes legal state, authority, or a relation
a consumer reads: independent reliance + cross-lane conflict review on the
landed range, before the next dependency is built on it. Re-adjudicate
forward priorities only when premises change — not as ritual. Verify claimed
CI failures on the integration checkout before acting.
