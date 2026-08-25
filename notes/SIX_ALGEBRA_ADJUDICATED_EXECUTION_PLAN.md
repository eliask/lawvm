> **Status (2026-08-11):** Adjudicated, agent-executable, non-normative
> implementation plan of record. It governs execution order and task boundaries
> for the six algebra integration plans. It authorizes reversible E0/E1 internal
> work only. It does not ratify a public schema, durable identity, source policy,
> authority protocol, or legal-finality claim.

# Six algebra owner frontiers — adjudicated execution plan

## 0. Purpose and precedence

This document converts the ChatGPT Pro consultation response into work packets that implementation agents can execute against the current
LawVM tree.

The consultation is advice, not authority. This plan accepts, narrows, or
rejects its recommendations against `AGENTS.md`, `CLAUDE.md`, the normative
architecture documents, and the owners that already exist in code.

This document has narrow precedence over the six domain plans for:

1. program order;
2. which tasks are executable now;
3. which tasks remain blocked;
4. independence terminology;
5. merge and review gates.

The six domain plans remain the detailed source for their invariants, carrier
semantics, test matrices, and current evidence:

- `FINITE_SELECTION_ALGEBRA_INTEGRATION_PLAN.md`;
- `SOURCE_MANIFESTATION_CORRECTION_INTEGRATION_PLAN.md`;
- `CANONICAL_OPERATION_CALCULUS_INTEGRATION_PLAN.md`;
- `CANONICAL_NORMATIVE_FORM_INTEGRATION_PLAN.md`;
- `PUBLIC_CLAIM_ALGEBRA_INTEGRATION_PLAN.md`;
- `AUTHORITY_FINALITY_ALGEBRA_INTEGRATION_PLAN.md`.

If this document and a normative spec disagree, the normative spec wins. If an
agent discovers that a task description is stale against current code, it must
bank the evidence and update this plan; it must not create a duplicate owner.

## 1. Adjudication

### 1.1 Accepted rulings

The following Pro conclusions are accepted:

1. Separate four roles in design and review:
   - **semantic producer** — emits a proposition from its canonical input;
   - **policy/designator** — selects or admits among propositions;
   - **checker/falsifier** — attempts to disprove a proposition;
   - **custodian/store** — preserves bytes, order, and CAS integrity.
2. Exact historical source identity is required before durable downstream
   roots; globally authoritative source currentness is not required for the
   first historical transition claim.
3. The next discriminating vertical is the real anchored FI operation-account
   path, not another generic algebra scaffold.
4. Independent checking means primitive reconstruction or constraint checking,
   not a second parser, selector, or replay kernel.
5. Finite-selection qualification may use a closed lower-level population plus
   constraints; it does not require a duplicate expected-result selector.
6. Entity/incarnation ownership belongs at the replay/timeline/lineage waist.
7. A bounded structure/text CNF profile may precede universal lineage identity,
   provided `entity_continuity = not_computed` remains explicit.
8. The first claim atom should concern a checked transition account, not “the
   law is correct.”
9. Historical result, dependency currentness, current reliance, and mutation
   authority remain distinct propositions.
10. AF3–AF6 remain absent until their prerequisites qualify and the human owner
    ratifies the threat, namespace, and transaction model.

### 1.2 Accepted with repository-specific correction

The consultation describes several owners as if their carrier foundations did
not exist. At the current head they do exist, but remain observation-only or
unwired. Agents must extend the existing owners:

| Consult concept | Current LawVM owner to reuse | Actual remaining work |
|---|---|---|
| Source account/history | `substrate/source_history.py`, `source_account_checker.py` | Bind the real FI witness through the shared source-history production adapter; do not create new parallel source record classes. |
| Primitive operation observation | `core/operation_observation.py`, wired from `core/apply_seam.py` | Carry the real anchored FI occurrence through normal replay into this existing capture; do not re-instrument generic `apply_op`. |
| Independent operation checker | `core/operation_account_checker.py` | Feed it independently reconstructed real FI state observations and total outcomes; do not build another checker. |
| Intrinsic identity types | `core/provision_identity.py`, observation-only `core/identity_ledger.py` | Add a production replay/timeline binding for one unambiguous creation/lineage witness; do not infer identity from address or content. |
| CNF selected-state adapter | `core/cnf_selected_state_adapter.py`, `cnf_replay_dossier.py` | Supply owner-bound identity, occupancy, selected-state root, and exact context. |
| Public claim evaluator/lifecycle | `core/public_claim_evaluation/`, `public_claim_lifecycle.py` | Add one production atom and frontend dossier adapter; persistence and public freeze remain later gates. |
| Immutable artifact storage | `core/stage_artifact_store.py` | Reuse only for immutable rebuildable artifacts. It is not an append-only semantic event store or authority CAS. |

### 1.3 Rejected or deferred rulings

1. **No broad pseudo-owner deletion tranche.** Existing blocker/audit carriers
   are useful if no production consumer treats them as authority. Task A0 is a
   reachability audit. Rename or delete only a concrete misleading live surface
   with a compatibility account.
2. **No new generic source classes.** The substrate already owns the relevant
   algebra. A FI adapter is required, not `SourceRecord` v2.
3. **No second generic apply instrumentation.** Apply-owned capture already
   exists. The missing seam is the anchored FI production crosswalk.
4. **No immediate generic CAS/event store.** Persistence is a high-regret
   substrate. First collect the source and claim lifecycle requirements from
   real semantic owners. A storage contract and two-consumer proof precede code.
5. **No public claim wording freeze.** The proposed wording is a candidate
   experimental projection until the human owner ratifies it.
6. **No public or durable identity freeze from the first FI vertical.** All new
   roots remain E0/E1 experimental and rebuildable.
7. **No AF implementation simply because a generic store later exists.** A
   storage substrate is never an authority owner.

## 2. Independence and stability vocabulary

Every task and report must use these levels rather than the unqualified word
“independent”:

| Level | Name | Meaning | Typical permitted sharing |
|---|---|---|---|
| I0 | integrity re-derivation | Recompute schema, bytes, hashes, roots, and reference closure. | Canonical encoders, schemas, hash constructors. |
| I1 | primitive reconstruction | Reconstruct a result from lower-level facts not selected by the result producer. | Immutable decoders and structural primitives; not producer status folding. |
| I2 | implementation diversity | A materially different implementation derives the proposition. | Specifications and test vectors. |
| I3 | documentary independence | Evidence comes through a different representation or archival lineage. | Stable identifiers and explicit crosswalks. |
| I4 | institutional independence | A different authority, signer, reviewer, or operator supplies the proposition. | A public protocol only. |

Required initial levels:

- finite-selection internal qualification: I1 constraint and population check;
- transition account: I1 before/after reconstruction;
- internal claim projection: I0 rebuild plus I1 dependency results;
- public cross-frontend operation/selection schema: I2 through UK;
- official source corroboration: I3 only where actually present;
- portable third-party authority: out of scope.

Stability levels:

| Level | Meaning | Allowed now? |
|---|---|---|
| E0 | Ephemeral internal carrier; no persistence promise. | Yes. |
| E1 | Experimental persisted/rebuildable artifact; deletable, no compatibility promise. | Yes, with version/domain label. |
| E2 | Versioned internal commitment; migration reader required. | Only after the plan's E2 gate. |
| E3 | Public/interoperable schema and wording. | Human-owner ratification required. |
| E4 | Authority-bearing durable record. | Blocked under this plan. |

## 3. Program success and explicit non-claims

### 3.1 First vertical success proposition

The first vertical succeeds only when LawVM can truthfully state:

> For one exact historical source bundle, one exact source occurrence, one
> canonical operation, and one committed pre-state, the production replay
> kernel produced a bounded transition. The existing operation checker
> reconstructed the changed frontier from the immutable pre/post states,
> checked the apply-owned primitive observation and receipt relation, accounted
> for the attempted operation and terminal outcome, and found no undeclared
> mutation under the declared experimental profile.

### 3.2 Mandatory non-claims

That result does not establish:

- that the bundle is the currently authoritative source;
- that the frontend's legal interpretation is uniquely correct;
- whole-work source, candidate, or operation completeness;
- documentary or institutional corroboration;
- oracle/consolidation correctness;
- cross-version entity continuity beyond the bound witness;
- public schema stability;
- mutation authority;
- historical or legal finality;
- current reliance eligibility;
- support for other FI operations or another frontend.

### 3.3 End-program outcome

The six-plan program is complete only when:

1. one real FI vertical meets §3.1;
2. one materially different UK vertical falsifies or qualifies the shared
   operation/selection identities;
3. source history/currentness is real for at least two materially distinct
   source transitions, while unknown semantics remain residuals;
4. selected-state identity/occupancy and a bounded CNF profile are production
   owned;
5. one real public-claim lifecycle is rebuildable and currentness-aware;
6. E2 internal schemas have explicit migration readers;
7. an AF gate either authorizes a future AF tranche or records exact remaining
   blockers. AF3–AF6 are not required to exist merely to call the safe six-plan
   integration program complete.

## 4. Dependency and merge order

```text
A0 owner/reachability audit
 |
 +--> SM-H1 exact FI historical source bundle
 |       |
 |       v
 +--> CO-R1 anchored FI apply crosswalk
         |
         v
     CO-R2 total actual outcome/account reconstruction
         |
         +--------------------+
         |                    |
         v                    v
      FS-R1                ID-R1
         |                    |
         +----------+---------+
                    v
                 CNF-R1
                    |
                    v
                  PC-R1
                    |
       +------------+-------------+
       |                          |
       v                          v
     SM-C1                      UK-X1
       |                          |
       +------------+-------------+
                    v
               STORE-D1 / E2 gate
                    |
                    v
                  AF-G0
```

`SM-C1` may start as an evidence-acquisition/audit lane earlier, but it may not
write shared source semantics until `SM-H1` has established the adapter shape.
UK witness discovery may run read-only in parallel with FI work, but UK shared
schema writes wait for the FI E1 vertical.

## 5. Agent and merge protocol

### 5.1 Models and concurrency

- Implementation and bounded audit packets go to Luna Max agents.
- Sol performs strategic adjudication and fresh adversarial review for CO-R1,
  CO-R2, identity freeze proposals, storage, public schema, and AF.
- Use at most three worker agents beside the orchestrator.
- Only one writer may touch the FI apply/replay/registry waist at a time.
- Every writing agent uses an isolated worktree pinned to the exact integration
  commit. Never resume an implementation agent in the main checkout.

### 5.2 Required agent handoff fields

Every task prompt must contain:

```text
task id and objective
exact base commit
owned files/directories
forbidden files/directories
canonical owners to reuse
proposition strengthened
mandatory residuals/non-claims
minimal real witness
negative/tamper witness
bounded test commands
affected CI command
stop/bank/delete triggers
required commit message
```

### 5.3 Commit discipline

- One task row below normally produces one cohesive commit.
- A discovery/audit task with no safe code change produces no commit.
- Do not mix carrier/schema changes, production wiring, and public wording in
  one commit.
- Merge in dependency order even if evidence discovery ran concurrently.
- After each merge, rerun the task's minimal reproduction before the next
  dependent task begins.

Suggested commit subjects:

```text
feat(source): bind anchored FI historical source bundle
feat(fi): crosswalk anchored operations into apply observations
feat(operation): qualify real FI transition reconstruction
feat(selection): own FI transition question population
feat(identity): bind FI selected-state identity and occupancy
feat(cnf): qualify experimental structure-text profile
feat(public): evaluate checked transition account claim
feat(source): qualify source currentness verticals
feat(uk): falsify shared transition account identities
feat(storage): persist semantic event streams with CAS
docs(authority): adjudicate AF prerequisite gate
```

### 5.4 Test cadence

For every code task:

1. run the exact target reproduction;
2. run its focused unit/tamper tests;
3. run `./scripts/ci.sh --affected <touched paths>`;
4. commit only when those are green or a failure is proven unrelated and
   recorded.

Approximately every four hours of active integrated work, or after two to
three dependent merges, run the bounded cross-plan suite in §13. Run full
`./scripts/ci.sh` only at a reliance merge/release checkpoint, consistent with
`CLAUDE.md`; do not run it after every small edit.

## 6. A0 — owner and false-authority reachability audit

**Status:** executable now; read-only by default.

**Objective:** distinguish harmless observation/blocker scaffolds from live
pseudo-owners. This is not a rename campaign.

**Primary files to inspect:**

- `core/operation_account.py`, `operation_account_checker.py`,
  `operation_observation.py`;
- `substrate/selection*.py`;
- `core/cnf_replay_dossier.py`, `cnf_owner_frontier.py`;
- `core/public_claim_surface.py`, `public_claim_lifecycle.py`;
- `core/authority_verifier.py`, `apply_seam.py`;
- FI/UK/NZ/SE production adapters and their tests.

**Required outputs:**

1. a table of semantic producer, policy, checker, and custodian per carrier;
2. proof that projection/public-claim types cannot flow into apply;
3. proof that AF3–AF6 constructors are absent/unreachable;
4. a list of names that are misleading only in prose versus actually consumed
   as semantic heads;
5. exact candidates for rename/deletion, each with consumers and migration
   impact.

**Allowed edits:** tests or docs that close a proven reachable false-authority
path. No semantic refactor merely to align terminology.

**Stop:** if a rename touches a public/serialized field, bank it for the E2/E3
gate. If no false reachability exists, report “no change” and continue.

**Bounded tests:**

```bash
uv run pytest -q \
  tests/test_apply_seam_authorization_gate.py \
  tests/test_apply_seam_phase_local_admission.py \
  tests/test_public_claim_typed_boundary.py \
  tests/test_authority_verifier_foundation.py
```

## 7. Source Manifestation/Correction executable plan

### SM-H1 — real FI historical source-bundle owner

**Status:** executable after A0; prerequisite for CO-R1 durable context.

**Proposition strengthened:** the exact FI witness uses a committed historical
source population under an explicit acquisition context. Currentness remains
`NOT_COMPUTED`.

**Canonical owners to reuse:**

- `src/lawvm/substrate/source_history.py`;
- `src/lawvm/substrate/source_account_checker.py`;
- existing FI acquisition/source-anchor path used by
  `tests/test_fi_source_anchor.py`.

**Preferred owned region:**

- new or existing FI source-history adapter module;
- `src/lawvm/finland/source_history_qualification.py`;
- new focused FI adapter tests;
- no shared substrate schema edit unless the existing production adapter cannot
  express the exact witness.

**Forbidden:** parsing new legal semantics, assigning correction kind from
filename/diff/date, overwriting bytes, declaring current authority, granting
selection/replay authority.

**Work:**

1. Bind explicit `affecting_work_id`, `affected_work_id`, source roles, and
   manifestation observations for the chosen `2021/978` / `2022/526` witness.
2. Use existing `ManifestationObservationEvent`, `SourceHistoryAccount`,
   `SourceAccount`, `SourceAccountHead`, and `SourceHistoryBundle` shapes where
   applicable.
3. Account for every required source role; missing bytes become typed
   unavailable/uncheckable residuals.
4. Run the shared source-account checker over an independently declared event
   population.
5. Emit exact historical bundle/account references plus
   `currentness = not_computed`.
6. Crosswalk the existing source occurrence/quote hash to the manifestation
   observation without changing the occurrence identity algorithm.

**Required tests:** byte mutation, role swap, missing role, duplicate
observation, same bytes/two observations, unavailable bytes, permutation
determinism, forged head, and the real source-anchor production path.

**Done:** the real FI witness has a checked historical source account/bundle;
no checkpoint label is presented as a source-account head; currentness and
correction semantics remain explicit non-computations.

**Stop:** if this requires new source identity semantics rather than an adapter,
write an identity decision record and seek Sol review before code.

### SM-C1 — source policy, currentness, and real correction verticals

**Status:** evidence acquisition may run now; semantic implementation follows
PC-R1 or when two real transition kinds are available.

**Required real cases:**

1. NZ multi-manifestation history with semantic transition kind unknown;
2. one genuine keeper republication;
3. one official corrigendum with an authoritative instrument/source relation;
4. one missing/digest-only historical manifestation;
5. one ambiguous/competing head.

**Work:**

1. Reuse the shared source account and policy/currentness carriers.
2. Keep observation order, policy-relative head, and legally designated
   authority distinct.
3. Implement dependency currentness as a new evaluation over historical
   dependencies; never mutate the historical result.
4. Bind generation plus head so H1→H2→H1 is stale until re-evaluated.
5. Classify only what documentary evidence proves. NZ generic transitions may
   remain a terminal outcome.
6. Produce invalidation plans for dependent selection/account/claim dossiers.

**Forbidden:** broadening enums to guesses, latest-observed equals legally
authoritative, source policy granting replay authority.

**Done:** at least the unknown-transition and official-correction cases are
production-owned; currentness can yield current, stale, ambiguous,
uncheckable, and not-computed with exact dependencies.

**External blocker:** if no official correction instrument is available, retain
that cell as A/E and complete every other executable part. Do not mark the plan
blocked as a whole.

### SM-E2 — internal schema graduation

**Status:** blocked until SM-H1 and SM-C1 cases exist.

Require deterministic rebuild, old-schema reader, competing head, unknown
transition, missing bytes, real republication, real official correction, and
human ratification of policy/identity before E2/E3 graduation.

## 8. Canonical Operation Calculus executable plan

### CO-R1 — anchored FI occurrence to existing apply-observation crosswalk

**Status:** highest-priority executable task after SM-H1. This is the single
writer FI apply/replay lane.

**Proposition strengthened:** a real anchored operation reaches the existing
apply-owned I1 observation/checker seam with exact subject and immutable
pre/post state.

**Canonical owners to reuse:**

- `core/operation_observation.capture_operation_observation`;
- `core/operation_account_checker.check_operation_observations`;
- `core/apply_seam.AppliedOp.operation_observation`;
- `core/promotion_chain_carriers/execution_subject.py`;
- FI operation outcome/account qualification modules.

**Owned region:**

- the FI replay/apply occurrence capture and batch-finalizer crosswalk;
- `src/lawvm/finland/apply_events.py` only through the single writer;
- `src/lawvm/finland/operation_account_qualification.py`;
- `src/lawvm/finland/effect_terminal_account.py` if terminal rows require it;
- focused FI source-anchor, outcome, account, and observation tests.

**Forbidden:** new generic checker, new generic apply kernel, join by list order,
changing mutation semantics, manufacturing a source anchor, portable permit,
public schema.

**Work:**

1. Select one simple anchored operation from the nine-operation real witness:
   whole-node replace/insert/repeal, unique target, no text patch, move,
   split/merge, separate commencement ambiguity, attachment, or group
   dependency.
2. Carry the existing source occurrence/effect/operation identities into the
   normal FI apply attempt.
3. Bind an `ExecutionSubject` to exact operation population, source bundle,
   profile, and before-state root.
4. Retain immutable per-attempt before and after IR values at the apply-owned
   boundary; do not reconstruct them later from a final aggregate state.
5. Feed those values and the existing receipt to
   `capture_operation_observation`.
6. Emit an explicit relation between intrinsic operation identity and producer
   receipt identity. Do not alter a legacy receipt ID silently.
7. Preserve truly unanchorable repeated/tag-split clauses as
   `IDENTITY_UNRESOLVED`.

**Required negative tests:** swapped receipts, reordered operations, foreign
source occurrence, stale subject root, before/after pair from another attempt,
receipt ID collision, and positional-join attack.

**Minimal reproduction:** the chosen real `2021/978` / `2022/526` occurrence
must reach `AppliedOp.operation_observation`; the predicted account/check row
must change from missing-owner to the exact next status.

**Done:** one real anchored landed operation reaches the existing checker with
source, subject, immutable state pair, receipt relation, and no identity
residual. No claim is made for the remaining operations.

**Stop:** if the crosswalk requires a post-hoc UUID, address/text identity, or
modification of the shared identity cardinalities, bank primitive observations
and request Sol identity adjudication.

### CO-R2 — total terminal outcome and reconstructed transition account

**Status:** executable after CO-R1.

**Proposition strengthened:** the checked account is total over the declared
attempted-operation population, not merely over landed writes.

**Work:**

1. Require exactly one terminal `OperationOutcome` for each attempted op.
2. Account applied, declared no-op, rejected-before-apply, failed, and exception
   outcomes; retain 0..N writes per outcome.
3. Encode the actual batch contract as `sequential_nonatomic`; a prefix may
   remain landed after a later failure.
4. Independently rederive before/after heads and changed paths.
5. Compare apply-owned primitive observations and receipt claims against the
   state diff.
6. Rebuild the neutral account root without consuming the producer-composed
   account or its status.
7. Retain unsupported families and missing non-landed facts as typed residuals.

**Required tests:** applied, zero-write no-op, rejected, failed, exception after
prefix write, omitted/surplus write, wrong path with honest-looking receipt,
false rollback, missing outcome, duplicate outcome, account-root tamper,
registry-root tamper.

**Done:** the real witness produces an I1-checked transition account with a
closed declared population and exact nonclaims. The producer-composed account
may remain as comparison evidence but is not the checker's actual input.

### CO-F1 — family and second-frontend qualification

**Status:** FI family additions are incremental; UK qualification follows the
E1 FI vertical.

Retain the current whole-node replace/insert/repeal matrix. Add families only
when their physical observation, occupancy, receipt, and negative path are
owned. Text/facet/heading/metadata, move/renumber/relabel, groups/rollback, and
precedence remain separate tasks, never “coverage metadata.”

E2 internal commitment graduation requires FI+UK, zero/multi-write cases,
non-landed outcomes, stable cardinalities, and an identity crosswalk reader.

## 9. Finite Selection executable plan

### FS-R1 — one real transition question surface and closed population

**Status:** executable after CO-R2; question-surface design can be prepared in
parallel with CO-R2.

**Proposition strengthened:** the selector is total and policy-conformant over
one declared, closed lower-level population. It does not claim the uniquely
correct legal answer in reality.

**Canonical owners to reuse:** `substrate/selection.py`, the new
`SelectionPartitionInput`, finite datasets/accounts, the RC0 checker as an
integrity/parity tool, and production timeline selection facts.

**Preferred owned region:**

- a new narrow FI transition-selection dossier adapter;
- `substrate/selection_universe_checker_rc0.py` only if it can be extended with
  constraint checks without preserving self-parity;
- otherwise one small constraint-checker module under `substrate/`;
- focused production-path tests.

**Forbidden:** expected result derived from selected rows, source census equals
candidate completeness, new selector, raw-text reparsing, absent inferred from
silence, public cell schema.

**Work:**

1. Define one `selection_question_id` and independently committed question
   surface for the exact pre-state/target query.
2. Derive cells from owner-bound source/timeline boundaries using
   `SelectionPartitionInput`; the selector may not choose its own cells.
3. Conserve every lower-level timeline/applicability fact to candidate,
   rejected candidate, named irrelevant fact, residual, or violation.
4. Commit the candidate population separately from result rows.
5. Run the existing selector/policy and emit a `SelectionAccount`/finite account
   head under an experimental domain.
6. Check missing/surplus cells, membership, eligibility, absence preconditions,
   ambiguity, and blocker conservation at I1.
7. Retain the exact-output expected-index checker only as a test-vector/parity
   surface; it cannot qualify the production selector when derived from it.

**Required tests:** missing/surplus fact, missing/surplus cell, selected
ineligible candidate, selected foreign candidate, empty population with
incomplete closure, duplicated cell, changed boundary owner/root, missing
scope, equal-rank conflict, omitted residual, permutation determinism.

**Done:** one real FI question has separate question, population, policy, and
result roots, with no self-derived expected table.

### FS-X1 — heterogeneous qualification and E2 gate

**Status:** follows UK-X1.

Use a UK question with materially different extent/savings/applicability
structure. If the shared cell schema needs FI-specific escape fields, return to
E1. E2 requires FI+UK, boundary migration policy, ambiguity, missing scope,
contingent time, and an old-schema crosswalk reader. Public E3 requires human
ratification.

## 10. Identity, selected state, and CNF executable plan

### ID-R1 — one replay/timeline-owned identity and occupancy binding

**Status:** design may run beside FS-R1; completion requires SM-H1 and CO-R2.

**Proposition strengthened:** one selected target is bound to a non-positional
entity/incarnation created by an owned source/lineage event, with explicit slot
occupancy and selection disposition.

**Canonical owners to reuse:**

- `core/provision_identity.py` identity carriers;
- `core/identity_ledger.py` migration evidence;
- `core/occupancy.py` mutation occupancy;
- timeline selection/materialization and tombstone results;
- `core/cnf_selected_state_adapter.py` as consumer, not producer.

**Owned region:** a replay/timeline production binding and selected-state
dossier module, plus focused identity/timeline/CNF adapter tests. Do not replace
address-keyed replay in this tranche.

**Work:**

1. Identify the exact initial/insertion creation event for the chosen target.
2. Construct `ProvisionEntityId`, `ProvisionIncarnationId`, version, and address
   assignment from owner-supplied source/event discriminators.
3. Bind ephemeral selected IR nodes to those identities only within the dossier
   build; never persist Python object identity.
4. Emit two distinct axes:
   - slot occupancy: absent/live/tombstone/reserved or the existing closed
     equivalent;
   - selection disposition: selected/not commenced/expired/out of scope/
     superseded/unsupported/ambiguous/address unresolved.
5. Commit semantic selected-state rows separately from serialized IR bytes.
6. Carry exact source, selection, transition-account, profile, time, branch,
   and language contexts.
7. Emit `identity_not_computed` for every unowned node rather than deriving from
   address, label, eId, text, or structural hash.

**Required tests:** sibling reordering, label reuse, content-identical reinsert,
repeal/tombstone versus absence, noncommencement versus absence, address move,
same-label new incarnation, orphan/duplicate binding, object-id leakage,
selected-state/context root tamper.

**Done:** the selected-state adapter is READY for the bounded target/state and
remains BLOCKED for every unbound row. This does not freeze universal identity.

**Stop:** if no exact creation/lineage event exists, the bounded identity is an
honest residual. CNF may proceed only under the non-identity structure profile.

### CNF-R1 — experimental one-sided structure/text profile

**Status:** executable after FS-R1 and the usable portion of ID-R1.

**Profile candidate:** `lawvm.cnf.structure_text.experimental.v0`; name remains
E1 and may change.

**Work:**

1. Consume only an owner-supplied selected-state dossier.
2. Canonicalize each input independently; never inspect the comparison partner.
3. Produce one total disposition per input unit: retained, named normalized,
   structurally collapsed with proof, explicitly elided, or blocked.
4. Carry `entity_continuity = not_computed` unless ID-R1 owns it.
5. Check idempotence, one-sidedness, totality, exact-context binding, and
   congruence for the already qualified whole-node families.
6. Use the transition/checkpoint comparator as first consumer, not a public API.

**Forbidden:** raw source/oracle reads, identity invention, occupancy inference,
pairwise normalization, public normative-equivalence language.

**Done:** one bounded pre/post selected-state pair has deterministic CNF
accounts and operation-congruence evidence with all exclusions visible.

### CNF-X1 — identity-bearing/cross-frontend graduation

**Status:** blocked until UK-X1 and real lineage cases.

Before E2/E3 identity-bearing CNF, cover renumber/move, repeal/reinsert,
split/merge, collision/ambiguity, two frontends, semantic versus representation
roots, migration readers, and human ratification.

## 11. Public Claim executable plan

### PC-R1 — real checked-transition atom and in-memory lifecycle

**Status:** executable after CNF-R1; evaluator work can begin after CO-R2.

**Candidate atom:** `lawvm.transition_account_checked.experimental.v0`. It is
not stable wording or schema.

**Canonical owners to reuse:** `core/public_claim_evaluation/`,
`public_claim_lifecycle.py`, `public_claim_surface.py` as projection/audit, and
the real FI dossiers from earlier tasks.

**Work:**

1. Add one evaluator rule whose exact proposition is the §3.1 transition
   account claim.
2. Bind named roots separately: historical source bundle/account, selection
   account, execution subject, transition account, selected-state/CNF accounts
   where used, evaluator policy, and registry epoch.
3. Produce the atomic result from existing checker facts; the evaluator must
   not call parsing, selection, replay, or CNF.
4. Build an in-memory append-only lifecycle containing declaration,
   evaluation, activation, retraction/supersession, and derived current view.
5. Keep result verdict and currentness as separate axes.
6. Project the exact nonclaims in §3.2.

**Candidate status meanings:** use existing enum names and treat the Pro wording
as experimental copy. Do not rename enums in this tranche.

**Required tests:** established atomic integrity, qualified composite,
blocked prerequisite, refuted, contradicted, unsupported, uncheckable, invalid,
not computed, stale dependency, re-evaluation, retraction, supersession,
projection rebuild, projection→apply rejection.

**Done:** one real historical claim is reproducibly evaluated and lifecycle-
projected without a positive currentness, reliance, or authority claim.

### PC-D1 / STORE-D1 — durable lifecycle and generic event-store decision

**Status:** design/audit after PC-R1 and SM-C1 requirements; implementation
blocked until the storage ADR passes Sol review.

**Required ADR:** inventory `stage_artifact_store.py`, manual-claim stores,
provenance storage, source histories, and API SQLite use. Decide whether to
extend, compose, or create a small generic append-only CAS stream. The store may
own only schema id, bytes, record hash, stream, previous head, generation,
append order, referential existence, and atomic CAS.

**Store must not decide:** source correction kind/currentness, selection,
identity continuity, CNF equality, claim verdict, reliance, or authority.

**Implementation prerequisites:** two real consumers (source and claim), typed
codecs, reopen/rebuild, generation+head CAS, idempotency, corruption rejection,
crash boundary tests, and no AF imports.

**Done:** source and claim semantic owners can durably rebuild their own event
streams through a storage-neutral interface. The store itself emits no semantic
status.

### PC-E2/E3 — claim schema graduation

E2 requires durable rebuild, all verdict branches, stale dependency,
retraction/supersession, a migration reader, and one real consumer. E3 also
requires materially different frontend evidence or two distinct consumers,
approved wording, no authority import path, and human ratification.

## 12. UK heterogeneous falsification plan

### UK-X1 — shared operation/selection/selected-state falsifier

**Status:** witness discovery executable now; shared-schema implementation after
the FI E1 vertical.

**Witness criteria:** exact affecting-source witness, different source
representation, an extent or savings context, deterministic simple operation,
production apply path, and obtainable before/after state. Prefer a simple UK
repeal/omission with extent over another FI-shaped whole-section replacement.

**Owned region:** UK frontend adapter and tests only. Shared core changes require
a separate serialized task after the UK report proves the need.

**Questions to falsify:**

- source occurrence ↔ semantic effect cardinality;
- effect → operation expansion;
- receipt granularity and multi-write outcome;
- extent/applicability population;
- rejected/non-landed outcome ownership;
- selected-state identity/occupancy context.

**Required tests:** source fragment versus whole source, extent mismatch,
savings residual, multi-write, repeal/tombstone, later reinsertion, receipt
swap, missing source unit, and FI-assumption negative.

**Stop:** if a shared type requires an untyped “extra metadata” field, do not
add it. Record the missing typed dimension and return the shared schema to E1.

**Done:** UK either qualifies the E1 shapes or produces a typed schema/cardinality
counterexample. A counterexample is successful falsification evidence.

## 13. Authority/Finality conditional plan

### AF-G0 — prerequisite decision gate

**Status:** executable only as an audit after SM-C1, UK-X1, and STORE-D1; no
positive authority code.

The gate must prove all of these before proposing AF3:

1. actual transition account reconstructed from apply-owned primitives;
2. exact proposal, execution subject, and before-state owner;
3. accepted and content-bound verifier/policy registries;
4. live source/dependency currentness owner;
5. required operation-family and heterogeneous-frontend qualification;
6. generic durable store with reopen/crash/ABA/interleaving evidence;
7. explicit local threat model;
8. human-ratified namespace, transaction, and terminology decision.

If any is absent, emit the existing typed blocker and stop. Do not add a new
aggregate frontier carrier.

### AF3 — process-local admission and isolated attempt

**Status:** blocked by AF-G0 and human ratification.

When authorized, the future task may introduce one private, unsupported-
serialization transaction context bound to exact namespace, generation, head,
subject, verifier, policy, and dependencies. It is single-use and invalid after
abort, commit, or dependency change. It is not a cryptographic capability and
does not defend against malicious code already inside the trusted process.

Primitive execution occurs only in an isolated workspace. Admission is
rechecked before execution. No shared state changes in AF3.

### AF4 — reconciliation

**Status:** blocked by AF3.

Reconstruct the actual account from isolated pre/post state and primitive
observations; compare under the ratified expected/actual relation; retain every
failure. Recheck dependencies and namespace generation/head before commit.

### AF5 — atomic namespace commit

**Status:** blocked by AF4 and an E4 storage decision.

The linearization point is one atomic append-and-advance CAS over
`(namespace, generation, head)`. Test crash at every boundary, retry,
idempotency, stale attempt, ABA, concurrent contenders, and reopen. A crash
before CAS publishes nothing.

### AF6 — historical commitment and current reliance

**Status:** blocked by AF5.

Expose distinct queries:

- `historically_committed_at_generation`;
- `dependency_currentness_at_head`;
- `currently_reliance_eligible_at_head`.

Do not use the unqualified term “finality.” External legal finality remains an
unsupported/external proposition.

### Permanent AF prohibitions

- no portable bearer permit;
- no serialized `authorized`, `current`, `valid`, or `final` bit as authority;
- no policy/confidence/official label as admission;
- no public claim or projection accepted by apply;
- no in-memory lock presented as durable atomicity;
- no AF semantics inferred from generic store availability.

## 14. Bounded cross-plan test suite

Run after every two to three dependent merges or roughly four hours of active
integration work:

```bash
uv run pytest -q \
  tests/test_fi_source_anchor.py \
  tests/test_fi_source_history_qualification.py \
  tests/test_source_account_checker.py \
  tests/test_operation_observation_capture.py \
  tests/test_operation_account_checker.py \
  tests/test_operation_family_matrix.py \
  tests/test_fi_operation_outcome_qualification.py \
  tests/test_fi_operation_account_qualification.py \
  tests/substrate/test_finite_selection_shadow.py \
  tests/substrate/test_selection_partition.py \
  tests/substrate/test_selection_universe_checker_rc0.py \
  tests/test_core_provision_identity.py \
  tests/test_core_identity_ledger.py \
  tests/test_cnf_selected_state_adapter.py \
  tests/test_cnf_checker.py \
  tests/test_cnf_congruence.py \
  tests/test_public_claim_evaluation.py \
  tests/test_public_claim_lifecycle.py \
  tests/test_public_claim_typed_boundary.py \
  tests/test_authority_verifier_foundation.py
```

If parser/lowering semantics change, add the downstream frontend integration
suite even when the affected selector would omit it. If storage code changes,
add reopen/corruption/concurrency/crash tests. If module/rule/docs inventory
changes, run the whole-graph naming, module-role, shard, regex, and notes gates.

The reliance merge runs full `./scripts/ci.sh` without a tight memory cap.

## 15. Stop, bank, parity, and deletion rules

### Stop

Stop the active task when it needs:

- positional/address/text identity;
- a new generic ontology to validate its own scaffold;
- a second parser, selector, replay kernel, or account checker;
- public schema or authority ratification;
- semantic currentness from weak metadata;
- changes outside the task's owned region;
- a result that can become positive only by dropping a residual.

### Bank

Bank:

- real source bytes and acquisition receipts;
- primitive apply observations;
- negative/tamper vectors;
- cross-frontend counterexamples;
- exact residual populations;
- schema migration examples;
- crash/interleaving traces.

Banked evidence grants no authority.

### Parity/replacement

A scaffold may be replaced only when the real owner consumes the same fixtures
and the production path reproduces the required accounting, including blockers.
Parity compares total value/evidence/residual/finding/coverage/authority output,
not only the positive value or root.

### Delete/demote

Delete or demote:

- selector-derived expected outputs presented as qualification;
- caller-constructed “actual” accounts once apply-owned reconstruction is live;
- checkpoint labels presented as source-account heads;
- projection schema audits presented as schema owners;
- positive authority carriers created before AF-G0.

Retain fixtures that still provide independent regression evidence.

## 16. Permanent residuals

Agents must not interpret these as an instruction to “finish” them by guessing:

- unavailable, digest-only, restricted, or lost source bytes;
- competing keepers or ambiguous source authority;
- unknown source-transition semantic kind;
- unresolved corrigendum legal effect;
- genuinely ambiguous source clause or operative span;
- unresolved target work, split/merge, or contingent commencement;
- unsupported operation family;
- open candidate population caused by incomplete lower-level sources;
- absent scope dimensions;
- undetermined entity continuity or same-label rebirth;
- oracle/replay temporal non-commensurability;
- unavailable documentary independence;
- historical result now uncheckable;
- current reliance requiring external policy/legal judgment;
- external legal finality.

A terminal residual is a successful output when it names the exact proposition
that cannot be established and blocks only its dependants.

## 17. Agent-ready task queue

This is the authoritative launch order. “Ready” is evaluated against the
current integration head before every launch.

| Order | Task | State at plan creation | Parallel group | Required reviewer | Commit expectation |
|---:|---|---|---|---|---|
| 0 | A0 owner/reachability audit | READY | P0 | Sol if a live false-authority path is found | No commit unless a concrete guard lands |
| 1 | SM-H1 FI historical source bundle | READY | P1 with UK read-only discovery | Sol bounded review | One cohesive adapter/witness commit |
| 2 | CO-R1 anchored FI apply crosswalk | waits for SM-H1 | serial FI writer | Sol fresh adversarial review | One production-wiring commit |
| 3 | CO-R2 total checked account | waits for CO-R1 | serial FI writer | Sol fresh adversarial review | One outcome/checker qualification commit |
| 4 | FS-R1 real question/population/account | waits for CO-R2 | P2 with ID-R1 design | Sol | One selection-owner commit |
| 5 | ID-R1 selected-state identity/occupancy | waits for SM-H1 + CO-R2 | P2 | Sol on identity semantics | One bounded owner-binding commit |
| 6 | CNF-R1 structure/text profile | waits for FS-R1 + ID-R1 result | P3 with PC evaluator prep | Sol | One CNF qualification commit |
| 7 | PC-R1 real claim/lifecycle | waits for CO-R2; full vertical waits for CNF-R1 | P3 | Sol; human before outward wording | One evaluator/lifecycle commit |
| 8 | SM-C1 currentness/corrections | real evidence partially blocked | P4 with UK-X1 | Sol; human for policy | Multiple commits by semantic vertical, never one speculative batch |
| 9 | UK-X1 heterogeneous falsification | discovery READY, integration waits for FI E1 | P4 | Sol | Frontend-only evidence commit, then separate shared change if required |
| 10 | STORE-D1 and E2 schema ADR | waits for PC-R1 + SM-C1 requirements | serial design | Sol; human for durable/public semantics | ADR first; implementation in later cohesive commits |
| 11 | AF-G0 | BLOCKED through tasks 8–10 | serial adjudication | Sol + human | Documentation/gate commit only |
| 12 | AF3–AF6 | BLOCKED | none | Sol convergence + human ratification | No code until gate opens |

### 17.1 Live execution snapshot (refreshed 2026-08-25)

The queue above was written before the first real verticals ran. The live
snapshot was first evaluated at integration head `6a9f65e75` and recorded by
documentation commit `131789547`. Those coordinates remain historical
evidence, not dispatch identities. The rows below are refreshed when their
production owner changes; the later bounded continuation is recorded in
`SIX_ALGEBRA_UNBLOCK_EXECUTION_PLAN_2026-08-12.md`.

| Task | Live state | Evidence / next safe move |
|---|---|---|
| A0 | complete, no code change | Reachability audit found no projection/public-claim/CNF/selection path into apply and no AF3–AF6 constructor path. |
| SM-H1 | integrated | `5fa848465`; real FI `2021/978 → 2022/526` historical bundle/account and source-anchor crosswalk; currentness/correction remain `not_computed`. |
| CO-R1 | bounded owner integrated; general closure open | The registered `2022/526 → 2021/978` member-slot owner now supplies exact execution-subject and resolver inputs at the production apply boundary. Its real witness emits two address-bound `INSERT` terminals with source-anchor, state, audit, and landed-receipt commitments. The occurrences remain evidence-only, retain `RESOLVER_TARGET_DIVERGENT` occupancy residuals, and do not prove a general ordinary-subject crosswalk or public identity. |
| CO-R2 | bounded terminal/account seams integrated; broader qualification open | The registered batch has typed terminal and account carriers, but unresolved occupancy and unqualified operation families remain explicit. Do not infer total qualification from landed writes, projection joins, or producer-composed neutral accounts. |
| FS-R1 | blocked by CO-R2 | Existing partition/selection carriers remain conservative; no real closed transition population is admitted. |
| ID-R1 | residual integrated | `c251f23db`; selected-state identity/occupancy is explicitly `identity_not_computed` where no replay/timeline owner exists. |
| CNF-R1 | blocked | Requires a usable FS dossier and owner-bound selected state; no identity-bearing CNF is minted. |
| PC-R1 | preparation complete, real atom blocked | Evaluator/lifecycle can remain conservative; no claim is evaluated without CO-R2/CNF roots and exact claim context. |
| SM-C1 | evidence-audit blocked | Official corrigendum/currentness owner, immutable before/after source revisions, and live source-head ownership are absent; retain typed `not_computed` residuals. |
| UK-X1 | read-only qualification blocked | Existing UK effect-owner report is conservative; no shared schema is changed before an FI E1 vertical. |
| STORE-D1 | blocked | No generic semantic event store until real source + claim consumers and a reviewed ADR exist. |
| AF-G0 / AF3–AF6 | blocked | Authority/finality prerequisites remain absent; no authority, namespace, durable CAS, or finality code is permitted. |

This snapshot supersedes the creation-time “State” column for dispatch. It is
not a new authority or schema contract. Safe parallel work remains limited to
measurement, cache/index shadowing, frontend-local evidence, and negative tests;
semantic promotion is serialized at the owners named above.

## 18. Definition of “genuinely blocked on all lanes”

The program is genuinely blocked only when every ready task above satisfies a
stop condition and no safe evidence acquisition, production crosswalk,
negative/tamper test, consumer inventory, storage ADR, or cross-frontend
falsifier can advance without:

- unavailable external evidence;
- a human-ratified D-class decision;
- a change outside authorized scope;
- or violation of a LawVM invariant.

One blocked plan does not block independent evidence work in another. A/E
source uncertainties and permanent residuals do not prevent the historical FI
operation-account vertical. AF remains blocked without blocking SM, CO, FS,
CNF, PC, or UK falsification.
