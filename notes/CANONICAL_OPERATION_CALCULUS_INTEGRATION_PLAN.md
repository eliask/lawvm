> **Status (2026-08-11):** Proposed, non-normative implementation plan.
> **Execution overlay:**
> `SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md` §§2, 4, 8, 17 governs the
> executable CO-R1/CO-R2 critical path. The generic apply-owned observation and
> independent checker already exist. The registered `2022/526 → 2021/978`
> member-slot owner now supplies a bounded real anchored occurrence path; the
> remaining work is general ordinary-subject closure, residual resolution, and
> full-family terminal/account qualification, not another checker or apply
> kernel.
> **Implementation status:** CO2--CO4 and the conservative CO5 dependency
> accounting seam are present as internal, non-authorizing carriers; the FI
> closed-batch dependency evidence view now validates retained closed-operation
> group/conflict rows and preserves predecessor/group owner gaps as typed
> blockers; the apply owner now runs closure/footprint checks before replay and
> emits a
> neutral transition account; an independent narrow checker covers whole-node
> replace/insert/repeal. The production apply seam now captures a typed
> before/after observation independently of the producer account, with an
> explicit parent/child-list receipt relation for insert/repeal. The FI
> execution-subject projection's optional-field expansion has a versioned
> candidate-identity crosswalk. CO1 source-identity ratification, atomic
> rollback, family migration, full CO7 production qualification, and public
> schema freeze remain open. The observation capture remains non-authorizing
> and does not make the bounded checker a public schema.
> **Planning basis:** committed LawVM head `076cc4cd1`; candidate patch
> SHA-256 `4e78a79e46af010cf9367f0e9f79887c85a1c6e32b85191a411b3de28fbe6ffd`,
> designed against `3423de5d7`. The candidate is a convergence specification,
> not a second operation kernel or production authority.
> **Source artifact:**
> `.tmp/canonical_operation_calculus/lawvm_canonical_operation_calculus_v1.patch`.

**Receipt-subject binding guard (2026-08-11):** The neutral producer-account
builder now emits `RECEIPT_BINDING_MISMATCH` when a supplied `WriteReceipt`
belongs to a different `LegalOperation.op_id`.  The guard is evidence-only and
keeps the independent checker as the reconstruction owner; it closes a
conservation gap where matching paths alone could otherwise make a foreign
receipt appear clean.  Guard-liveness is pinned by
`tests/test_operation_calculus_completion.py::test_neutral_account_rejects_receipt_from_a_different_operation_subject`.

**Explicit identity crosswalk row (2026-08-11):** CO1 now exposes an internal
`OperationIdentityCrosswalk` row from each compatibility `op_id`/sequence to
the intrinsic effect/occurrence identities. Missing source anchors remain a
row with `occurrence_id=None` and the original typed residual code. The row is
evidence-only (`replay_authorized=False`) and does not ratify source identity
or freeze a public schema. Guard-liveness is pinned by
`tests/test_operation_calculus_apply_seam.py::test_identity_emits_explicit_legacy_crosswalk_without_granting_authority` and
`test_identity_crosswalk_retains_unresolved_occurrence_as_a_typed_row` and
`test_identity_crosswalk_retains_blank_legacy_id_as_a_residual`. Blank legacy
IDs are retained as compatibility evidence with a named residual; they never
become a replacement identity.

**FI terminal-outcome conservation seam (2026-08-11):** The production FI
qualification path now exposes
`finland.operation_outcome_qualification.qualify_fi_operation_outcomes`. It
consumes the retained `FiPromotionApplyBatchClosed` occurrence envelopes and
maps only their closed terminal enum plus typed receipt/no-op/failure/exception
witnesses to an evidence-only `applied`, `declared_noop`, or `rejected` row.
`NO_APPLY_PASS` is not treated as a no-op from unchanged state: without the
exact FI idempotent observation it remains a typed residual and strict mode
rejects the report. Failed candidates and exceptions remain distinct rejected
subtypes, while the existing FI operation-account qualification still owns
source identity, state, receipt, and footprint blockers. The report carries no
replay or mutation authority and does not mint a core `NoOpRecord` or public
outcome schema. Guard-liveness is pinned by
`tests/test_fi_operation_outcome_qualification.py`, including the real landed
batch path, the real idempotent repeal path, failed/exception terminal rows,
and strict missing-witness rejection. Atomic rollback, CO1 source-identity
ratification, and full CO7 qualification remain open.

The adapter also validates the closed-batch occurrence tuple, contiguous
invocation ordering, and exact execution-subject binding before projecting
terminal outcomes. A forged or structurally incomplete batch therefore stops
at the evidence seam instead of producing an apparently total outcome report;
`tests/test_fi_operation_outcome_qualification.py::test_outcome_adapter_rejects_unowned_occurrence_shape_and_subject_binding`
pins this guard without adding replay or mutation authority.

**Outcome-matrix/batch-binding hardening (2026-08-11):** The FI outcome row
carrier now enforces a terminal/disposition/subtype/witness matrix: an
`APPLIED` row must be `LANDED` with an after-state and landed receipt/audit
witness, while an uncheckable applied attempt must retain a residual. The
same rule applies to the exact FI no-op, failed-record, and exception witness
cells. `FiOperationOutcomeQualificationReport` only reports `qualified` when
the production adapter has bound the rows to the exact
`FiPromotionApplyBatchClosed` owner and the rows reproduce that batch; a
directly constructed report remains explicitly blocked evidence. This closes
the adversarial `APPLIED + APPLIED + UNCHECKABLE` and hand-built-report gaps
without creating authority or a durable/public schema. Guard-liveness is
pinned by the two additional tests in
`tests/test_fi_operation_outcome_qualification.py`.

**Core outcome-carrier matrix guard (2026-08-11):** The core
`OperationOutcome` owner now rejects contradictory direct construction: an
`applied` result can only be `landed`/`recovery_rewritten` without a no-op
witness, a `declared_noop` result requires the exact `declared_noop` subtype and
`NoOpRecord`, and a `rejected` result requires a rejected subtype, no no-op
witness, and at least one typed residual.  The independent observation checker
still preserves a forged subtype as `OBSERVATION_SUBTYPE_MISMATCH` while
reconstructing a matrix-valid evidence carrier, so malformed observations do
not escape conservation as a constructor exception.  This is an internal,
non-authorizing guard and does not freeze a public outcome schema.  Guard-
liveness is pinned by
`tests/test_operation_calculus_completion.py::test_live_outcome_carrier_rejects_inconsistent_disposition_subtype_matrix` and
`tests/test_operation_account_checker.py::test_observation_checker_conserves_forged_subtype_after_carrier_guard`.

**Outcome/account identity binding guard (2026-08-11):** `NeutralTransitionAccount`
now rejects a composed account whose `OperationOutcome.operation_identity`
differs from the account identity, and the independent account checker emits
the distinct `OUTCOME_IDENTITY_MISMATCH` residual when a malformed carrier is
presented through the production boundary.  The guard remains evidence-only;
it does not make the producer account an execution authority.  The coherent-
root tamper witness is
`tests/test_operation_account_checker.py::test_checker_rejects_outcome_identity_foreign_to_account_identity`.

**FI outcome/account evidence crosswalk (2026-08-11):** The FI actual-operation
account adapter now binds the existing production
`FiOperationOutcomeQualificationReport` to each
`FiOperationAccountQualificationReport` by execution subject, ordered
member/op/terminal rows, and the outcome report root/status.  The adapter
derives the outcome report from the exact closed batch unless a caller supplies
an already production-bound report; an unbound or foreign report is rejected at
the typed boundary.  Non-landed rows now distinguish a missing outcome owner,
a blocked outcome witness, and the still-missing independent account facts.
This closes the prior account/outcome ownership gap without converting FI
no-op or failure evidence into a core `NoOpRecord`, receipt, replay permit, or
public schema.  Production guard-liveness is pinned by
`tests/test_fi_operation_account_qualification.py`, including a landed
crosswalk, an exact idempotent no-op outcome with the distinct account-facts
blocker, and unbound/foreign crosswalk rejection.  Stable source/occurrence
identity, independent non-landed account facts, full family coverage, and
second-frontend qualification remain open.

**Closed-batch qualification wiring (2026-08-11):** The exact
`FiPromotionApplyBatchClosed` owner now exposes lazy
`operation_outcome_qualification` and `operation_account_qualification`
properties.  Both delegate to the existing adapters over the retained closed
occurrence tuple; the account property passes the batch-bound outcome report
through the exact crosswalk.  These properties add no stored/public fields,
do not rerun apply, and retain `replay_authorized=False` and
`authorizes_mutation=False`.  The production-path witness is part of
`tests/test_fi_operation_account_qualification.py` and checks that both
property roots match the direct adapter results.

**Receipt/account parent-child relation owner (2026-08-11):** The apply-owned
`ReceiptObservationBinding.PARENT_CHILD_LIST` relation is now consumed by the
neutral operation-account owner as a typed `ReceiptObservationRelation`.  The
raw child-target receipt path remains retained, while the independently
observed parent child-list path is bound under the named relation before the
account can become qualified.  This closes the prior account residual for the
already-qualified whole-node `INSERT`/`REPEAL` observation shape without
forgiving an arbitrary receipt mismatch.  The account root and independent
checker projection include the relation, and malformed producer/effective
path joins fail at the typed account boundary.  CNF4 now consumes this owner
for whole-node `INSERT`; `REPEAL` remains blocked until a selected-state
tombstone/occupancy owner exists.  The production witness is
`tests/test_cnf_congruence.py::test_cnf4_bridge_qualifies_real_apply_seam_whole_node_insert`.
The relation, account, and CNF binding remain non-authorizing evidence; no
receipt schema, replay permit, or public account is frozen.

# Canonical Operation Calculus — Integration and Delegation Plan

## 1. Decision

LawVM should incorporate the candidate's missing algebraic closure around the
existing canonical-operation waist: intrinsic effect/occurrence identity, total
outcomes, declared/observed footprints, atomic groups, dependency/conflict
semantics, and neutral transition accounts.

It should not replace the existing `LegalOperation`, `CanonicalIntent`,
`EffectIntent`, `LegalAddress`, `IRNode`, occupancy, timeline, or receipt owners.
The implementation strategy is family-by-family consolidation through current
production seams, followed by deletion of compatibility semantics once parity
is proven.

## 2. Canonical owners

- `notes/CANONICAL_OP_SEMANTICS.md`: normative owner of the distinction among
  `LegalOperation`, `CanonicalIntent`, and `EffectIntent`;
- `src/lawvm/core/canonical_intent.py`: typed action, target, and execution
  contract;
- `src/lawvm/core/ir.py`: `LegalAddress`, `IRNode`, `LegalOperation`, selectors,
  payload and evidence riders;
- `src/lawvm/core/semantic_types.py` and `occupancy.py`: structural action,
  facets, occupancy, and transition vocabulary;
- `src/lawvm/core/tree_ops.py` and `apply_seam.py`: mutation implementation and
  exact-state admission/accounting seam;
- `write_receipt.py`, `observed_write_audit.py`,
  `mutation_boundary_proof.py`, `mutation_accounting.py`,
  `mutation_events.py`, and `receipt_totality.py`: actual mutation and
  conservation evidence;
- `op_ordering.py`, `cross_act_same_moment.py`, and frontend ordering adapters:
  dependency, precedence, and ambiguity;
- `effect_intent.py` and `effect_lowering.py` own the
  `EffectIntent → TemporalEvent → timeline/PIT` path, while
  `timeline*.py`, `temporal*.py`, and `effect_lifecycle.py` own temporal
  effects, identity/lineage, and PIT state separately from structural intent;
- `promotion_chain_carriers/execution_subject.py` and the FI batch owner bind
  source-coupled members; `group_id` on `LegalOperation` is not by itself an
  atomic transaction proof;
- `promotion_chain_carriers/transition_account*.py`: draft neutral account and
  reconstruction/validation work.

The candidate reference `Address`, `Slot`, `LegalState`, effect classes, and
`TransitionAccount` are test-oracle vocabulary only.

## 3. Adopt, adapt, bank, reject

| Candidate design | Disposition | LawVM interpretation |
|---|---|---|
| Closed resolved-operation waist | Adopt | An executable op has exact action, target, payload/tombstone, time, provenance, group, and execution contract; unresolved fields block lowering. |
| Effect identity versus occurrence identity | Adopt | Same semantic effect can recur without erasing source occurrence/history. |
| Address versus entity/incarnation | Adopt principle | Evolve through existing intrinsic lineage; never use address or position as entity identity. |
| Applied / declared-no-op / rejected | Adopt | A no-op is successful only for an explicitly idempotent contract and emits a typed no-op/account record. It does not emit `WriteReceipt` unless a separate receipt contract changes. |
| Declared and observed footprints | Adopt | Mutation proof compares allowed paths with independent observed writes. |
| Neutral transition account | Adopt incrementally | Compose existing receipts, audits, migrations, findings, residuals, coverage, and roots. |
| Atomic groups and explicit predecessors | Adopt | Coupled source semantics fail/commit as a group; Python order never decides. |
| Commutation of independent effects | Adapt | Only after complete conservative footprints prove independence. |
| Node/facet/text operation separation | Adopt | Prevent lower-granularity ops overwriting hosts. |
| Replace coverage modes | Adapt | Reuse current execution contracts; do not add overlapping enum semantics. |
| Temporal/applicability operations | Adapt separately | Preserve current structural-versus-`EffectIntent` distinction; do not force one evaluator enum. |
| Relabel/move identity preservation | Adapt | Requires lineage events, destination occupancy, collision, and PIT proofs. |
| Split/merge | Bank | Needs total bidirectional identity account and real heterogeneous source witnesses. |
| Public state/effect/account schema v1 | Bank | No identity/hash freeze before crosswalk, independent implementation, and owner approval. |
| Candidate state/evaluator in production | Reject | Would create a second core/replay kernel. |
| Unknown/custom/opaque operation that continues | Reject | Unknown family remains typed residual/rejection. |

## 4. Identity and schema decisions

### 4.1 Semantic effect identity

Define the canonical semantic body that makes two effects equal. Include only
fields that change the semantic effect; source span, effect moment, group,
ordinal, predecessors, receipts, and emitted lineage events belong to the
occurrence/account planes. A source-provided split/merge map may be part of the
effect payload only after its own identity proof. The body must use existing
exact `LegalAddress`, payload, execution contract, and typed applicability/
temporal semantics.

### 4.2 Occurrence identity

Bind occurrence identity to stable source-unit identity, exact source
anchor/span, effect moment, atomic-group identity, and explicit predecessor
facts. Parser row number, list index, lxml object identity, or an `expr#N`
counter cannot survive. If an intrinsic discriminator is not available, emit
unresolved identity.

### 4.3 Entity/incarnation identity

Address is a locator. Repeal/reinsertion, same-label rebirth, move/relabel,
split, and merge require explicit lineage semantics. Any existing identity
scheme change emits a versioned crosswalk and semantic-equivalence check.

### 4.4 Transition account identity

Do not alias candidate `lawvm.transition_account.v1` to the current draft/RC
account. Ratify categories, ordering, exclusions, cross-category constraints,
and expected/actual ownership first. Preserve old roots as old-schema evidence.

## 5. Work stages

### CO0 — Full operation-constructor and consumer census

Inventory every construction and semantic read of `LegalOperation`,
`CanonicalIntent`, typed riders, temporal events, occupancy policies, grouping,
ordering, receipts, migrations, and transition-account fields. Classify each as:

- canonical owner;
- compatibility projection;
- frontend-local idiom;
- evidence-only rider;
- representation regression;
- unclosed/residual-producing constructor.

Produce a family matrix for replace, insert, repeal, text/facet patch,
relabel/move, temporal/applicability, and all legacy/custom actions. Name the
production entrypoint and real witnesses for each.

Stop before editing if the same semantic family has two live owners. Adjudicate
one replacement path and retirement plan.

### CO1 — Effect/occurrence identity and crosswalk

Add internal, non-public projections for semantic effect body and source
occurrence body using current types/root functions. Prove:

- same effect in two instruments has one semantic identity and two occurrences;
- different payload/target/time/contract changes effect identity;
- different source/span/group/predecessor changes occurrence identity;
- input order and hash seed do not matter;
- no positional/source-display/oracle identity leaks.

Existing stored op ids are preserved only as compatibility evidence. Audit every
producer (including `source_id:sequence` forms), classify positional ids as
non-canonical, and emit `old_op_id → occurrence_id/effect_id` crosswalk rows.
Never use a legacy id for new identity, precedence, or conflict resolution.

### CO2 — Canonical closure validator

Primary seam: lowering output before replay.

For one family at a time, validate that action, exact target, payload/tombstone,
effective metadata, applicability, execution contract, source occurrence,
group, and predecessor semantics are closed. Return:

```text
closed executable operation
or typed blocked candidate with complete residual/finding account
```

Replay never repairs a missing field or re-reads raw prose. Strict mode rejects
any operation whose family-specific closure proof is incomplete.

### CO3 — Total outcome and explicit no-op algebra

Make every apply attempt yield exactly one typed outcome disposition bound to the
operation occurrence, state head, target, before/after, and evidence. The
top-level classes are `applied`, `declared_noop`, and `rejected`, with explicit
subtypes for `skipped`, `failed_candidate_write`, `uncheckable`, recovery
disposition, and invariant rejection. `applied` may have `WriteReceipt` rows;
`declared_noop` has a `NoOpRecord`/account row; `rejected` has a rejection or
typed residual. Explicitly define idempotence for each admitted family.

### CO4 — Footprints and neutral transition account

Project declared target/migration/recovery/editorial paths from the closed
operation. Independently observe writes through the live apply seam. Build the
neutral account from existing evidence owners and prove:

- observed writes are a subset of declared regions;
- every declared mutation is accounted as applied/no-op/rejected;
- migration and lineage leaves are total;
- findings/residuals/coverage are monotone;
- account roots exclude only an explicit closed set of run-local metadata;
- the account remains non-authorizing.

This stage is a dependency of the authority/finality plan.

### CO5 — Atomic groups, predecessors, conflicts, and rollback

Model source-coupled members as an explicit group with intrinsic identity and
predecessor DAG. Validate acyclicity and exact membership before mutation.
Current FI batch behavior is only sequential accounting/partial-landing
evidence; atomic rollback is a blocked qualification target until a future
process-local transaction/commit owner proves it. Never claim rollback or
atomic commit from `group_id`, Python ordering, or a batch summary. Same-moment
incompatible effects remain ambiguity unless a typed legal precedence proof
orders them.

Transport sequence/input order is usable only for already independent,
non-conflicting operations. It cannot resolve an unresolved same-moment
conflict. Coverage `SELF_ONLY` is unsupported until a named owner maps it to
the current `CoverageMode`; do not silently map it to `EXACT`.

Commutation is an optimization/proof only when conservative footprints and all
semantic dependencies are disjoint. It never supplies legal precedence.

#### Bounded FI dependency evidence (2026-08-11)

`core.operation_dependencies.OperationDependencyEvidence` now retains the
exact typed `ClosedOperationDependencyInput` rows, canonical
`OperationOrderRecord` projections, and the one conservative graph result.
The carrier validates that the graph reproduces those rows and exposes group,
predecessor-edge, and conflict rows without granting replay authority. Its
atomic-commit property is permanently false while the current owners only
provide sequential apply evidence.

The FI production owner exposes this account as the lazy,
non-authorizing `FiPromotionApplyBatchClosed.dependency_evidence` property.
`finland/promotion_dependency.py` derives footprints, group IDs, ordinals, and
typed predecessor claims only from the detached operation frame and typed
closed-operation result. It preserves a blocker matrix when the FI occurrence
owner cannot supply an exact predecessor occurrence ID or the batch's subject
descriptor is not retained on the closed result; no sequence/list-order
fallback is introduced. A real `finalize_fi_promotion_apply_batch` path test
asserts exact group/conflict/predecessor rows, the missing predecessor binding,
and `atomic_commit_proved=False`.

This is a qualification observation only: the existing FI state chain remains
sequential, partial landing remains visible, and no rollback, replay
semantics, authority, or public schema is changed. CO5 remains blocked for
atomic rollback and for FI predecessor binding until those fields have a
named owner and a typed source witness.

### CO6 — Family migration

For the Core/Finland address-closed migration, use this qualification and
serving-cutover order:

1. exact whole-node replace under the initial structural-only profile;
2. permanent whole-node repeal with `PositiveOccupantRemovedLocusRetained` and
   a checked address-locus negative region;
3. exact fresh whole-node insert at a newly admitted locus, with topology
   consequence `PositiveOccupantInsertedAtNewLocus` and a checked positive
   assignment; fresh insertion excludes a locus with an existing checked
   address-negative region; that case requires a separately checked
   reenactment or reassignment profile and is not fresh insertion;
4. exact typed facet insert/replace once its facet-path, occupancy, receipt,
   and checker owner is qualified;
5. bounded exact-locus text patch with a typed selector and expected count;
6. relabel, renumber, and move with lineage/collision/PIT proof;
7. split/merge only after real total identity witnesses.

This is an operation-family qualification overlay within the Core/Finland
migration. The Six Algebra adjudicated execution plan remains the owner of
cross-algebra program order and readiness.
This is migration and qualification order, not legal precedence or same-
moment execution order. Synthetic evidence may cover independent families out
of sequence, but it does not authorize a serving cutover before these
prerequisites. Effective-time partial order and explicit precedence remain
owned by `LAWVM_EFFECTIVE_TIME_PLAN_PROGRAM.md`; source, list, and dictionary
order never resolves a conflict. Applicability and temporal effects are
orthogonal prerequisites handled by their existing owners; this list does not
serialize them after the operation families or establish legal precedence. A
text-patch profile may precede the general facet family only when every text-
dependent facet in its exact locus is either covered by a qualified closed
typed component and account, including an explicitly typed empty population
where the profile permits emptiness, or is explicitly declared not applicable
by that profile.

For each family, run a shadow projection first, prove exact target/payload/root/
footprint/receipt/lineage/outcome parity, switch one production path, then
remove the compatibility semantics that the new owner supersedes.

#### Exact facet insert/replace remains a typed blocker (2026-08-11)

The next facet family is not promoted by the current generic apply owners.
`LegalAddress.special` identifies a concrete typed facet (for example a
heading), but the structural tree diff observes the physical child path under
the host node.  At the same time, a faceted `REPLACE` whose payload is the
heading child is currently classified by the generic footprint helper as a
payload-key change and can widen its declared boundary to the root; a faceted
`INSERT` has no exact facet-child occupancy/receipt relation.  The independent
observation checker therefore cannot distinguish an exact heading/meta write
from an unauthorized host-node or sibling write.  Treating the host diff as
proof would violate the mutation boundary and representation-regression
rules.

The closure seam now retains concrete typed facet operations as
`facet_replay_unsupported` residuals (strict mode blocks before materializer),
and the independent checker emits `target_facet_unsupported` for the same
shape.  This is a bounded negative qualification witness, not a new action or
public schema.  `WHOLE_ACT` remains its separate existing family; text patch,
relabel, move, and legacy `HEADING_REPLACE` remain blockers.  Promotion
requires one owner for a facet-specific physical path, exact occupancy, and a
receipt/checker relation, followed by an independent before/after witness.

### CO7 — Independent account/checker qualification

Expose closed transition leaves to an independent checker that imports neither
frontend parsing nor mutation execution. Reconstruct actual accounts from
independently decoded primitive observations; the current RC reconstruction
comparison is not independent proof. Mutated operations, receipts, footprints,
group membership, lineage, and account roots must be rejected. This stage
supplies the verified input needed by authority/finality and public claims.
CO1 remains blocked until the source-manifestation plan ratifies stable
source-unit/revision identity.

#### Bounded observation-snapshot witness (2026-08-10)

`core.operation_account_checker.check_operation_observations` is a narrow,
non-authorizing checker seam for whole-node `replace`/`insert`/`repeal`.  It
accepts `OperationObservationSnapshot`, whose changed paths and state heads are
supplied independently; receipt paths are treated only as claims checked
against those paths.  It reconstructs identity, outcome, footprint relation,
residual codes, and the neutral account root without consuming a
`NeutralTransitionAccount` or calling a materializer.  The test suite includes
a live `apply_op` witness and a tampered producer-account test.

This bounded witness does not close CO7 production qualification.  Before any
production readiness claim, the named owner must cover the qualified family
matrix, bind the source lane and observation completeness, and run the checker
across the required FI and second-frontend paths.  The capture and checker
remain evidence/qualification surfaces, not admission or authority inputs.

#### Apply-owned capture witness (2026-08-11)

The bounded structural owner now exists at
`core.operation_observation.capture_operation_observation` and is wired to the
real `core.apply_seam.apply_op` return for `IRNode`/`IRStatute` states.  It
recomputes the before/after tree diff and canonical state heads, carries typed
no-op/rejection facts, and invokes the independent checker without consuming
`NeutralTransitionAccount`.  The result is exposed as the internal,
non-authorizing `AppliedOp.operation_observation` carrier; char-span lanes stay
explicitly outside this structural owner.

The production capture owns the receipt granularity relation
`core.operation_observation.receipt_parent_child_list.v1`: for an exact
whole-node insert/repeal whose receipt names the child and whose independent
diff is exactly the parent child-list path, it retains the raw receipt claim
and separately records the parent-path projection handed to the checker.  The
adapter requires operation/action/id/bound-path/landed-path agreement and does
not forgive a tampered claim.  Synthetic production-path tests cover replace,
insert, repeal, declared no-op, rejection, and tampered receipt/snapshot
claims.  This advances CO7 from a checker-only witness to a bounded production
capture qualification; it does not close the full FI/second-frontend matrix,
identity ratification, or any authority/public-schema gate.

The bounded matrix now includes exact whole-node `insert` and `repeal` witnesses
whose independent tree diff is the parent child-list boundary, plus explicit
declared-no-op and rejection head-preservation checks.  The live synthetic
`apply_op` insert path also has a negative guard: its current receipt names the
legal child target while the conservative structural diff names the parent,
so a raw receipt fed directly to the checker reports `audit_violation` rather
than forgiving the mismatch.  The apply-owned capture now supplies the named,
independently carried parent-child-list relation for this exact shape while
retaining the raw claim.  The shared producer receipt owner is unchanged, so
broader CO4 receipt parity and the full production family matrix remain open;
the adapter is bounded qualification evidence, not a public receipt-schema
replacement.

#### Typed operation-state carrier (2026-08-11)

The outcome projection now names its supported before/after state carrier as
the closed `IRNode | IRStatute | CharSpanState` union. Generic apply seams use
an explicit local cast at this compatibility boundary; an unsupported runtime
state still produces the existing typed `state_head_unavailable` residual and
cannot authorize replay. This removes the semantic `object` annotation from
the operation-outcome waist without narrowing the generic apply kernel's
frontend parameter. The hostile-state test remains an explicit cast at the
test boundary.

#### Production family qualification matrix (2026-08-11)

`core.operation_family_matrix.build_operation_family_qualification_matrix`
now consumes the apply-owned capture rows as a total, typed production-path
matrix.  `tests/test_operation_family_matrix.py` drives the real `apply_op`
seam for whole-node replace, insert, and repeal, and drives typed rejection
captures for the currently unsupported renumber, move, heading-replace,
text-patch, and metadata families.  The matrix qualifies only the three
independently checked whole-node families; every unsupported row remains a
named blocked disposition.  Missing required families, opposite dispositions,
and action families outside the declared set are typed matrix mismatches, so
the production batch cannot silently present partial coverage as CO7
qualification.  The carrier is explicitly non-authorizing.

**Canonical family-shape gate (2026-08-11):** The independent account checker
now delegates qualified-family classification to
`core.operation_closure.operation_family`, rather than checking only the
surface `StructuralAction`.  A `REPLACE` carrying a typed `TextPatchSpec` is
therefore retained as an `ACTION_UNSUPPORTED`/`patch_text` blocker in the live
apply capture, and the production matrix cannot borrow the qualified
whole-node `replace` row.  This closes a conservation gap without adding a
family owner: text patch remains an explicit qualification frontier until it
has its own exact physical observation and receipt relation.  The live
guard-liveness witnesses are
`tests/test_operation_account_checker.py::test_replace_with_text_patch_stays_unsupported_as_a_distinct_family`
and
`tests/test_operation_family_matrix.py::test_family_matrix_does_not_accept_replace_shaped_text_patch`.
The checker and matrix remain evidence-only (`replay_authorized=False`).

**CNF4 declared-no-op bridge (2026-08-11):** The existing total outcome
algebra's explicit `DECLARED_NOOP` row is now consumed by the bounded CNF4
whole-node `REPLACE` bridge. Qualification requires the exact no-op subtype,
an idempotent `NoOpRecord`, equal state heads and CNF roots, no receipt, and no
observed changed paths; a neutral operation-account root is re-derived and
must be supplied to the checker. This is an evidence-only congruence witness,
not an applied operation or replay permit. Other action families and any
no-op claim without the typed account remain blocked with conserved residuals.

**Independent observation-head shape guard (2026-08-11):** The bounded CO7
checker now rejects independently supplied before/after observation heads that
are not canonical `sha256:<64-hex>` semantic state commitments, retaining the
typed `OBSERVATION_STATE_HEAD_INVALID` residual for each malformed side.  This
prevents an arbitrary label from crossing the observation waist as if it were a
state root; it does not reconstruct legal state or grant checker/replay
authority.  The negative witness is
`tests/test_operation_account_checker.py::test_observation_checker_rejects_noncanonical_state_heads`.

This is the bounded fallback while the FI promotion batch's separate
dependency/group finalizer remains the owner of its batch contract.  That
owner currently exposes sequential partial-landing accounting and does not
prove atomic commit or rollback; no `group_id`, input order, or dependency row
is promoted by this matrix.  Full CO7 still requires the FI and second-
frontend family matrix, stable source/occurrence identity evidence, and a
typed group/rollback owner.

**Receipt residual conservation guard (2026-08-11):** Independent operation
account reconstruction now emits one canonical
`RECEIPT_AUDIT_MISMATCH` residual per receipt/observation divergence rather
than duplicating the same code. The existing no-op/foreign-receipt witness
asserts the exact multiplicity, preserving deterministic account roots and
total residual accounting without changing apply behavior.

#### FI actual-operation qualification audit (2026-08-11)

`finland.operation_account_qualification.qualify_fi_operation_accounts` now
consumes the real `FiPromotionApplyBatchClosed` occurrence rows as a bounded,
non-authorizing adapter.  For an `APPLIED` occurrence it takes the typed
`LegalOperation`, immutable before/after IR snapshots, and exact landed
`WriteReceipt` already retained by the FI apply owner, recomputes the state
diff, and delegates the check to
`core.operation_account_checker.check_operation_observations`.  It does not
consume `NeutralTransitionAccount`, derive identity from labels/position, or
reinterpret FI findings and no-op strings.  Missing/non-landed facts remain
typed row blockers.

The original FI qualification fixture reaches the checker with an applied
receipt and both state snapshots but remains `BLOCKED`: its operation's source
anchor is absent, so the checker emits `IDENTITY_UNRESOLVED`.  This is the
intended evidence result, not a reason to manufacture an effect/occurrence
identity.  The adapter is therefore a production-path reconstruction witness,
not a claim that FI has qualified CO7.

**Real source-anchor witness (2026-08-11):** The corpus-gated
`2021/978` -> `2022/526` replay now proves that the existing FI acquisition /
parse-witness path can carry exact per-clause anchors through lowering.  Its
nine emitted operations all have a retained raw-byte `SourceAnchor`, and
`project_operation_identity` produces non-empty effect and occurrence ids with
no identity residuals; quote hashes are checked against acquired bytes in
`tests/test_fi_source_anchor.py`.  This removes *identity* as a universal FI
blocker, but does not promote the replay result to an account: the actual
operation adapter still needs independently supplied before/after observations,
non-landed outcome/account facts, and complete family coverage.  The separate
`2025/368` repeated/tag-split fixture remains unresolved by design and retains
its typed residual.

**Anchored-to-apply crosswalk audit (2026-08-11):** The anchored replay path
does not yet close the apply-owner seam.  Its normal receipts/audits are
producer evidence only: `promotion_apply_occurrences_out` is empty, no
per-operation immutable before/after IR pair is retained, and no anchored
terminal-outcome owner is present.  Receipt subtree hashes cannot stand in for
those snapshots, and receipt ids differ from the intrinsic operation ids, so
order or legacy-id joins are forbidden.  The 2022/526 execution-subject
candidate/resolver owner is likewise absent; the pinned 2000/1021 producer
account cannot be reused.  This is the exact crosswalk frontier for the next
CO7 tranche.

The current actual-operation matrix is:

| Subject | Typed actual facts | Independent result | Blocking owner gap |
|---|---|---|---|
| Core apply seam (synthetic IR) | before/after IR, recomputed paths, landed receipt, typed no-op/rejection facts | bounded replace/insert/repeal rows can qualify | remaining action families and cross-frontend parity |
| FI closed promotion occurrence | `LegalOperation`, immutable before/after IR snapshots, landed receipt/audit for applied rows, and bound terminal-outcome report | identity qualifies on the anchored `2021/978` -> `2022/526` witness; the existing closed-batch fixture remains blocked | independent non-landed account facts; complete family coverage; a production crosswalk from anchored replay occurrences into the closed apply owner |
| UK `UKEffectRecord` | typed effect/source-row identity and applied metadata | no actual-operation reconstruction | independent before/after state plus receipt/audit owner and operation binding |
| NZ `NZSourceDocument`/`NZVersionDiff` | typed source-version/history and structural-diff witnesses | no actual-operation reconstruction | canonical operation binding, before/after state, receipt/audit, and outcome owner |

UK and NZ source/effect rows remain evidence-only; neither row family is an
independent actual-write account.  Atomic rollback, group/predecessor closure,
source identity ratification, and public schema decisions remain blocked.

#### CO7 owner-frontier audit decision (2026-08-11)

No additional cross-jurisdiction owner-frontier carrier is warranted at this
stage.  Such a carrier would duplicate the existing typed reports without
adding an independently produced observation: the FI adapter already runs the
core checker on its real closed-occurrence snapshots and receipt, while the UK
and NZ reports intentionally stop at effect/source-version evidence.  The
existing production guards are therefore the canonical blocker surface:

| Frontend | Exact blocker that must be owned before actual-account qualification |
|---|---|
| FI | independent non-landed account facts, complete family coverage, and a production crosswalk from the anchored replay occurrence owner into the closed apply/account owner; identity remains a typed residual for genuinely unanchorable clauses |
| UK | canonical operation binding, independently supplied before/after state, receipt/audit relation, and total applied/no-op/rejected outcome owner for `UKEffectRecord` rows |
| NZ | canonical operation binding, independently supplied before/after state, receipt/audit relation, and total applied/no-op/rejected outcome owner for `NZSourceDocument`/`NZVersionDiff` rows |

The stop condition is exact: do not add an aggregate owner report until one of
those frontends supplies all four typed actual-operation inputs (identity,
state pair, receipt/audit, and outcome) from a source path independent of
producer-account reconstruction.  At that point the frontend adapter must add
one synthetic witness, one real production-path guard-liveness witness, and a
tamper/negative case.  Until then, the FI checker residual and the UK/NZ
source/effect owner reports are sufficient evidence-only blockers.  No address,
label, position, XML path, oracle row, operation id, or report status may fill
the missing identity; no replay, authority, portable permit, or public schema
is implied by this decision.

### CO8 — Public schema decision

Only after production parity across FI and a materially different frontend,
independent vector reproduction, full family support matrix, migration
crosswalk, and owner ratification may an operation/occurrence/account schema be
declared public. Unsupported families remain explicit.

## 6. Scaffold controls

| Scaffold | Stop | Bank | Parity/replacement | Delete |
|---|---|---|---|---|
| Candidate reference evaluator | Needs a generic ontology, durable schema, or more scaffolding chiefly to test itself | Preserve vectors/counterexamples | Production family matches exact semantic delta and rejection traces | Keep only independent fixtures/oracle; no live adapter |
| Shadow operation adapter | Reinterprets raw source or authorizes replay | Unsupported families as typed residuals | Target/payload/root/footprint/receipt/lineage/outcome parity | Remove after real owner consumes fixtures |
| Legacy `LegalOperation` compatibility | New code begins reading old fields semantically | Preserve old persisted objects and explicit adapters | All production consumers read the canonical closed projection | Remove semantic reads; retain decoder/crosswalk while artifacts exist |
| Draft account bridge | Cannot independently reconstruct categories | Keep draft roots/versioned residuals | Neutral account reproduces qualified cases and catches tamper | Retire RC only by explicit schema migration |

## 7. Delegation map

All lanes pin the same exact base commit. Independent lanes use separate
worktrees; semantic-owner merges and any dependent follow-up are serialized.

| Lane | Owned region | Forbidden region | Deliverable |
|---|---|---|---|
| CO-A census/adjudication | specs, constructor/consumer inventory, family matrix | production mutation | owner/crosswalk/retirement decisions |
| CO-B identity/closure | canonical intent, operation projection, identity and closure validators | tree mutation, authority, public claims | intrinsic effect/occurrence and closed-op result |
| CO-C apply/receipt | selected family in tree/apply seam plus receipts/audits | parsers, other families, authority minter | total production outcome and footprint proof |
| CO-D timeline/lineage | typed relabel/move/temporal lineage and PIT tests | source-language parsing and generic core idioms | identity-continuity account |
| CO-E account/checker | transition account and independent checker | mutation and source interpretation | neutral account validation/tamper suite |
| CO-F frontend witnesses | one FI and one distinct frontend family | shared carrier/schema ownership | real corpus source and negative witnesses |
| CO-R adversarial review | read-only integrated diff | all writes | reliance, identity, rollback, and precedence review |

Only one writer touches shared operation/apply/receipt owners. FI apply/replay
and finding-registry changes remain serialized under the repository protocol.

## 8. Test and evidence matrix

Every migrated family includes:

1. isolated synthetic action/target/contract case;
2. full source/frontend/lowering/replay path, not only the validator;
3. real FI corpus witness and a distinct second-frontend witness;
4. nearby negative shape and unsupported-family residual;
5. strict-mode closure and mutation-boundary rejection;
6. no-leak check for synthetic ids, raw source, reference types, and positional
   markers in `IRNode`, `LegalAddress`, timelines, accounts, and projections;
7. guard-liveness for every new blocking diagnostic;
8. occupancy mismatch, absent replace, occupied insert, duplicate slot, and
   lower-granularity host-overwrite cases;
9. `declared_noop → NoOpRecord`, `applied → WriteReceipt`, and
   `rejected → typed rejection/residual`, with exactly one outcome;
10. undeclared sibling/parent write and migration-path tampering;
11. group member-two failure, rollback, cycles, missing predecessor, and input
    permutation;
12. same-moment ambiguity without legal precedence and proof-bearing override;
13. lineage/PIT expectations for relabel, move, repeal/reinsert, and collision;
14. independent account tampering and mutated-certificate rejection;
15. independent primitive reconstruction rather than same-type account equality;
16. production partial-landing behavior is distinguished from any future atomic
    commit proof;
17. performance/profile checks for footprint and repeated lookup paths.

## 9. Cross-plan dependencies and escalation

- Source correction supplies stable source-unit/revision identities for
  occurrence identity.
- Finite selection may use operation occurrences as candidates only after CO1.
- Authority/finality depends on CO4 and CO7.
- Public claims consume checker results, never operation objects as authority.
- CNF congruence depends on the admitted operation contract and cannot define it.

Owner adjudication is required for effect/occurrence body fields, address/entity/
incarnation derivation, transition-account schema, temporal occurrence identity,
same-moment precedence proof vocabulary, and public schema freeze. Split/merge
or cross-compartment identity that lacks real witnesses is banked, not guessed.

## 10. Definition of done

The calculus is integrated when one canonical owner exists for each admitted
semantic family; every source effect becomes a closed operation or typed
residual; intrinsic effect, occurrence, entity, and incarnation identities are
distinct; every apply attempt has a total outcome and exact footprint/account;
groups and conflicts are explicit; independent checking rejects tamper; FI and
a second frontend hold; compatibility semantics have retirement paths; no
reference model or raw text enters replay; and neutral objects never grant
mutation authority.
