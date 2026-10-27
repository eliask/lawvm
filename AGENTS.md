> **Status (2026-10-26):** Current. Client-neutral operating contract for all
> agents. Normative section numbers §0–§5. Invariants §1.0–§1.12 are stable
> citation targets (there is NO §1.13 — regex/recognizer doctrine is §1.11 +
> §1.12, expanded in §2.4/§2.5). Docs citing “AGENTS.md §1.13” are stale.
> Observed size ~20 KiB after unification (further compression welcome);
> detailed owners stay in `notes/`, not here.

# LawVM Agent Guide

LawVM treats legislation as an executable state-transition system: amendment
acts are programs that mutate a statute tree. Agents compile, replay, and
account — they do not invent legal state.

This file is the **single root contract**: semantic floor, working/review
rules, verification entrypoints, and navigation. Client invocation details
are on-demand in `docs/AGENT_CLIENTS.md`. Current frontier and model routing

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
dropped. Forward-only: later stages may cite earlier representations as
evidence but must not re-derive semantic authority once a typed owner exists
(§1.12). Planes stay type-distinct (§2.10).

Machine form: `notes/DISCIPLINE_GATES.md`. Architecture:
`notes/LAWVM_ARCHITECTURE_INDEX.md`, `notes/LAWVM_PIPELINE_CONTRACT.md`.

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
dataclasses. Address levels are explicit.
`notes/LAWVM_PYTHON_LANGUAGE_AND_EXECUTION_STANDARD.md`.

### 1.10 No broad exception swallowing; fail loud
No bare `try`/`except` to keep compilation moving. Missing mappings and
load-bearing unknowns emit distinct named diagnostics (with clause snippets
~300–400 chars when about source text), never silent guesses.

### 1.11 No surface predicate authorizes legal state
Raw prose/regex/substring checks are prefilters only. Proof is typed
(references, clauses, carriers, findings, rejected records).

### 1.12 No representation regression
Once a typed waist owns a phenomenon, later stages must not re-derive its
meaning from a lossier representation. Raw text may be a witness or parser
input, not a semantic escape hatch. `notes/REGEX_TO_GRAMMAR_MIGRATION.md`.

---

## 2. MUST-ALWAYS — Engineering Discipline

### 2.1 Heuristics & rule families
Affecting legal text/structure/targets/timelines/filters needs: rule ID,
family tag, source witness, before/after if mutating, finding, strict-mode
behavior, synthetic test, and corpus regression when corpus-motivated. New
named families are explicit changes. Unclassifiable input → typed residual.

### 2.2 Scope confidence
Track how scope was obtained. Explicit scope must not be overwritten by
live-unique fallback; fallback emits a finding and may be strict-rejected.

### 2.3 Core vs frontend boundary
`core/` owns shared IR/`LegalAddress`/tree_ops/timeline/PIT/canonical
op-effect/migration/findings/authority. Frontends own acquire→adjudicate.
Mutation only via `tree_ops` on `IRNode` — never mutate parsed source trees
after parse. Do not promote jurisdiction idioms into core before
cross-frontend proof. See also `src/lawvm/core/AGENTS.md`.

### 2.4 Regex vs recognizer
Single fixed-shape predicate → regex via `compile_classifier_regex`. A family
of related patterns → one structured recognizer. Bound quantifiers; no
adjacent unbounded quantifiers; module-scope compiles; adversarial perf tests.
`notes/REGEX_TO_GRAMMAR_MIGRATION.md`.

### 2.5 One parser per family, typed residue
One canonical parser per construction family. Unmanaged second recognizers
are audit debt. Shadow/audit lanes need no replay authority, parity criteria,
and a deletion plan. Unparsed input → registered typed residual.

### 2.6 Lab notebook; rule of three; then crystallize
Discovery sediment is allowed; the third same fix shape demands abstraction.
### 2.6a Scaffolding must buy evidence
Name the primary seam; buy near-term evidence; state stop/bank/parity/deletion
triggers. Scaffolds do not invent authority, timeline, identity, migration,
persistence, or publication truth, nor a second unratified compiler.

### 2.7 Performance
Profile single-statute paths before hypothesizing. Index hot lookups; evict
source-root caches after last use. Never optimize away findings/strict-mode.

### 2.8 Timeline, lineage, identity
Identity is intrinsic and versioned — never positional. Moves/renumbers need
migration events + PIT expectations. Identity-scheme changes need crosswalks.

### 2.9 Tests for every meaningful change
Synthetic + corpus (when corpus-motivated) + finding assertion + negative +
strict-mode where applicable + no-leak. Guard-liveness: drive violators
through the **full production path**. Parser changes need downstream
integration too. See `tests/AGENTS.md`.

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
Packet names its designated gate. Distinguish: exact counterexample;
changed-relation contracts; candidate-return cone; reliance merge. Tip-banked
reds that reproduce with the candidate removed may be labeled residuals — not
expanded into unrelated tip repair; unattributed/candidate reds still block.
Run `ci.sh` directly (not under `uv run`); use `uv run` for Python tools.
**Never** gate with raw `pytest tests/` (`@network`/`@slow`). Fail closed if
requested RAM isolation cannot be created — numbers owned by `scripts/ci.sh`.
Known clean-tree reds: `notes/ARCHITECTURE_LEAK_LEDGER.md`.

### 3.7 Repair report
Gate; files; invariant/phase/family; witness; old→new; emission; strict-mode;
tests; corpus; residual risk; family vs statute-local.

---

## 4. WHERE-TO-LOOK

**Conflict precedence.** User task scope does not authorize silent legal-state
mutation. Binding notes control semantics until superseded.

**Repo map.** `src/lawvm/core/`; jurisdiction frontends under `src/lawvm/`;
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
routing policy / launch briefs (`docs/AGENT_CLIENTS.md`). That routing does
not authorize arbitrary reviewer substitution or sandbox downgrades.

- Settled packets: revalidate base, prerequisites, ownership, governing spec;
  then build. No compulsory premium kickoff. New EV-order tranches need
- One writer per coupled waist (FI apply/replay/registry; permit lifecycle;
  receipt-root canonicalization; finding registry). Safe parallelism needs
  explicit owned and forbidden regions.
- Before new carrier/schema/identity/capability: search for an existing
  canonical owner. Authority-spine duplication is STOP.
- Pin exact commit hashes for worktrees; verify the isolated checkout and pin
  before writes; recreate gitignored `data/*.farchive` symlinks. Fix red bases
  as new commits — never amend after lanes pin.
- Falsification-first for unsettled families: enumerate → counterexamples →
  name relations → shared hostile attack → one justified integration +
  predecessor deletion. Owner:
- Owner ratifies outward authority and schema freezes; record decisions in
  durable artifacts (status summaries only link).
- Highest-regret forks may escalate to owner-mediated Pro via
- Reliance-safety: never overclaim wire exactness, mint authority from
  evidence/confidence, treat same-representation readers as independent
  corroboration, consume α/Clopper-Pearson as gates, or present censuses as
  “% of law correct.”
- **Claim prohibition ≠ construction prohibition.** A STOP names the prohibited
  action and the exact missing premise; preserve it until an authorized
  decision supersedes it. Failure to qualify a semantic value does not, by
  itself, prohibit design or implementation of the missing owner under a valid
  construction mandate. A valid negative investigation closes that
  investigation, not every possible successor. A construction review returning
  REWORK must identify the counterexample, unmet obligation, actual
  incompatibility, or external dependency. A scheduler decision to idle is not
  a new semantic invariant. This does not authorize ignoring an explicit STOP.

### 5.1 Review / rework convergence

Implements the iterate-to-CLEAR rule for authority-adjacent and
reliance-sensitive work (§5 above). Fresh adversarial review remains mandatory
for authority-adjacent repairs; this section reduces avoidable serial
discovery, not review depth or the acceptance standard. A **REWORK** is an
identified defect or unmet proof obligation, not a review-progress label.
Missing necessary evidence is **INCOMPLETE**, not CLEAR. Independent
acceptance is required for consequential semantic/authority changes;
implementer self-review never substitutes.

1. **Freeze a review candidate.** Bind the exact base/head, working-tree
   delta, proposition/scope, applicable specification, real positive witness,
   negative cases, downstream consumer, and nonclaims. One integrator owns the
   mutable implementation boundary. Freeze that candidate during a review;
   assess subsequent edits against a new head.
2. **Collect the material failure set in one pass.** The designated reviewer
   searches the complete bounded semantic cone, not just the first
   counterexample. Group findings by defective relation/mechanism. Each
   load-bearing finding identifies: stable within-packet ID; exact
   source/consumer and trust cut; concrete counterexample or precisely missing
   proof/evidence; consequence for the claimed result; and the acceptance
   condition. The reviewer may mark a finding INCOMPLETE if its required source
   evidence cannot be accessed.
3. **One rework batch per returned finding set.** The integrator retains a
   compact issue-to-test matrix (ID → actual defect → fix/explicit frontier →
   positive control → adverse test → status), closes related material findings
   together, runs the smallest owning relation/consumer gates, and supplies one
   exact-head revised candidate. Disposable worklogs stay in `.tmp/reports/`;
   substantive accepting/rejecting reviews, controlling decisions and STOPs
4. **Fresh review with deltas.** Review the entire changed relation and its
   affected consumers again, including new possible bugs. Report each prior
   finding FIXED / STILL OPEN / SUPERSEDED, and each NEW finding with the new
   current-head witness or missing obligation. A prior CLEAR can reopen when a
   concrete changed dependency or newly demonstrated contradiction warrants it.
   Conversely, do not re-review settled unrelated relations as ritual. The
   reviewer can return CLEAR only at the specified gate, or with explicit
   separately accounted below-gate limitations; old IDs closed is insufficient.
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
   or repair disjoint tooling. Give each a pinned base, owned/forbidden paths,
   concrete deliverable and STOP. They must not edit the disputed relation or
   decide its authority. The integrator alone reconciles and serializes
   cutovers.
7. **No premium polling loop.** Capture reviewer process exit, report and
   provenance with the existing queue/log tooling. An in-progress stream or
   preliminary REWORK expectation is not a terminal verdict. If no independent
   task remains, checkpoint the current status rather than invent leaves.

After integrating a wave: independent reliance + cross-lane conflict review on
the landed range. Re-adjudicate forward priorities only when premises change —
not as ritual. Delegated work needs exact candidate, owned/forbidden regions,
and required output; the delegator retains integration responsibility. Verify
claimed CI failures on the integration checkout before acting.

---

Detailed client commands: `docs/AGENT_CLIENTS.md`.
