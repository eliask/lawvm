> **Status (2026-08-11):** Proposed, non-normative implementation plan.
> **Execution overlay:**
> `SIX_ALGEBRA_ADJUDICATED_EXECUTION_PLAN.md` §§2, 4, 10, 17 governs ID-R1,
> CNF-R1, and cross-frontend graduation. Existing intrinsic identity carriers
> and the CNF selected-state adapter are reused; the missing product is the
> replay/timeline-owned production binding. A bounded structure/text profile
> may proceed with explicit `entity_continuity = not_computed`.
> **Implementation status:** the constructive CNF foundation, congruence
> checker, independent expected-universe checker, and a narrow immutable-IR
> selected-state adapter are present as read-only, non-authorizing projections.
> The adapter requires caller-owned intrinsic identity/occupancy bindings and
> blocks missing or unsupported state; it does not infer identity from eId,
> labels, position, or text. FI/UK replay-level guard qualification and
> source-unit commitment binding are covered. The selected-state qualification
> seam now records a typed, projection-only blocker and exact owner join when a
> materialized product lacks those bindings; the real FI `2009/953` legal-PIT
> witness confirms that `ReplayProducts.identity_ledger` is migration evidence
> with intrinsic-identity residuals and that address-keyed timelines do not
> provide node identity or occupancy. Real FI/UK product wiring therefore
> remains qualification-blocked until those frontends supply complete versioned
> identity/occupancy bindings. A rebuildable replay-dossier adapter now
> packages real FI materialized products while preserving explicit blockers for
> missing selected-state roots and account-head context; structural hashes are
> not promoted to CNF state roots. The real FI dossier now crosses into the
> public-claim layer only as a context-bound blocker result; a dossier-qualified
> projection remains `NOT_COMPUTED` until the independent expected-universe/
> checker owner is bound. `ReplayResult.cnf_replay_dossier` now exposes that
> same read-only dossier through the real FI production result without
> manufacturing selected-state or account-head roots. Profile/transformation-account qualification and
> public schema freeze remain open. The public-claim projection consumer now has
> an explicit read-only descriptor-owner audit
> (`public_claim_surface.py::qualify_public_schema_projection`): matching CNF or
> projection roots are rebuild evidence only, while absent owner-ratification and
> consumer-crosswalk links remain typed blockers. No CNF digest or public claim
> result is admitted as a schema decision, legal state, or replay authority.
> **Sweden second-frontend audit (2026-08-11):** The typed Sweden
> source-history production path is covered by the bounded report
> `sweden/second_frontend_qualification.py` and its real-path test. It exposes
> source-account commitments only; it has no owner-supplied selected-state
> root, intrinsic node/incarnation identity, occupancy/tombstone binding, or
> selected-state/account-head context. The report retains each as a distinct
> `SE.CNF.*_OWNER_MISSING` blocker and does not derive identity from labels,
> eIds, position, text, or structural hashes. CNF-F remains blocked for Sweden
> pending those owners.
> **UK second-frontend audit (2026-08-11):** The archive-backed UK effect-feed
> path is covered by `uk_legislation/second_frontend_qualification.py` and its
> real-fixture test. Its typed effect-row roots are source evidence only; no
> selected-state root, intrinsic node/incarnation identity, occupancy binding,
> or selected-state/account-head context is exposed. The report retains each
> as a distinct `UK.CNF.*_OWNER_MISSING` blocker and never derives identity from
> labels, eIds, position, text, or structural hashes. CNF-F remains blocked for
> UK pending those owners.
> **Identity/occupancy/account-head owner-frontier audit (2026-08-11):**
> `core/cnf_owner_frontier.py` is the bounded, non-authorizing join report
> used by FI's `ReplayResult` dossier adapter and the UK replay-state adapter.
> It reports intrinsic entity/incarnation identity, occupancy/tombstone,
> selected-state-root, and account-head owners as separate statuses and
> blockers. FI `IdentityLedger` migration rows and address-keyed
> `ProvisionTimeline` rows, and UK replay mutation/migration/timeline
> side-channels, remain evidence only. The report records labels, eId/id,
> position, and rendered/source text as forbidden identity sources; it never
> fabricates a selected-state root, occupancy proof, account head, or public
> schema. The focused production-path test passes on a UK replay fold and
> retains a real-FI test (skipped only when the canonical Finlex archive is
> absent). CNF-F remains blocked until frontend owners supply a complete
> one-to-one binding and exact account context. When a caller does supply a
> selected-state owner commitment, the report now retains and re-hashes that
> exact root (rather than only a presence bit); this is evidence binding only
> and does not qualify CNF or enter the public schema.
> **Explicit selected-state owner crosswalk (2026-08-11):** The selected-state
> qualification seam now accepts an optional, re-derivable crosswalk whose rows
> join an ephemeral materialized-node handle to the existing observation-only
> `ProvisionEntityId`/`ProvisionIncarnationId` carriers and an owner-supplied
> occupancy. Optional `AddressAssignmentId`, identity-schema crosswalk, and
> operation-identity crosswalks remain locator/lineage/effect evidence; they
> cannot manufacture a missing row. Crosswalk-only lineage or operation evidence
> therefore remains blocked, and direct bindings that disagree with crosswalk
> rows emit a typed mismatch rather than relying on order. No FI/UK replay
> product currently supplies these rows, so this closes the exact hand-off
> contract without claiming a frontend qualification or changing replay state.
> **CNF semantic-carrier shape guard (2026-08-11):** The CNF2 foundation now
> rejects lookalike facet, attribute, extension, projected-unit, disposition,
> witness, and residual rows at construction rather than allowing an
> attribute access failure or dynamic row to cross the typed waist. This is a
> totality/type-boundary repair only; malformed rows remain rejected and no
> identity, selected-state, equivalence, or replay authority is inferred. The
> guard-liveness witness is
> `tests/test_cnf_foundation.py::test_semantic_rows_reject_lookalike_facet_attribute_and_extension_carriers`.
> The same exact-type boundary now covers nested identity, selected-state,
> projection-account, predecessor, and profile carriers, so subclass-overridden
> roots cannot enter through a trusted parent. The production-path witness is
> `tests/test_cnf_foundation.py::test_cnf_nested_carriers_reject_subclasses_at_construction`;
> this remains a typed-boundary repair only and adds no CNF, replay, or
> authority semantics.
> **Planning basis:** committed LawVM head `076cc4cd1`; candidate patch
> SHA-256 `3f1e20f5c7218afd29c1c23e66eaa9f40de9425df242d167dcc6c28f3cdc2f3a`,
> designed against `3423de5d7`. The candidate supplies design evidence only;
> it is not a canonical legal-state schema or an authority source.
> **Source artifacts:** `.tmp/lawvm_canonical_normative_form_v1.patch` and its
> companion `.zip` delivery.

**CNF checker exact-waist guard (2026-08-11):** The foundation
`check_cnf_projection` seam now rejects subclass/lookalike projection,
selected-state, profile, and expected-context carriers before reading derived
roots. This closes a bounded stale-root entry path; the independent checker
already rejects non-exact `CNFProjection` and `CNFExpectedUniverse` inputs.
The guard is a typed boundary/conservation check only: it does not infer CNF
identity, selected-state/account ownership, schema status, authority, or
replay semantics. The production-path witness is
`tests/test_cnf_foundation.py::test_checker_rejects_lookalike_root_carriers_before_rederivation`.

**CNF4 bounded operation-owner bridge (2026-08-11):** The first closed CNF4
families are now qualified through the existing core apply seam for
identity-preserving whole-node `REPLACE` and `INSERT`. `bind_cnf_operation_account` consumes
the exact `AppliedOp.transition_account` owner plus complete before/after CNF
projections; it domain-separates and re-derives declared/observed footprint
roots, binds the neutral account root, and emits no transition account when the
operation family, account, or projection is blocked. The congruence checker
re-derives those roots from the supplied `NeutralTransitionAccount` instead of
comparing unlike hashes, while retaining the legacy observation-only input
shape for compatibility. `tests/test_cnf_congruence.py` covers the production
`apply_op` path, a strict unsupported-attribute projection, and an unsafe
`REPEAL` negative. `INSERT` uses the apply-owned named parent-child-list
receipt relation: the raw child-target receipt remains evidence while the
independent parent diff is bound into the neutral account before CNF roots are
joined. `REPEAL` remains blocked because this selected-state seam has no
owner-supplied tombstone/occupancy relation for the removed intrinsic
identity. Text patches, relocation/renumbering, repeal, frontend corpus
qualification, and any public/schema/authority promotion remain open. No
identity, source universe, replay permit, or legal equivalence claim is
manufactured.

**CNF4 exact-subject guard (2026-08-11):** The operation-account bridge now
recomputes the intrinsic operation projection and compares both effect and
occurrence ids with the supplied neutral account before binding CNF roots. A
foreign account paired with a structurally similar replacement remains
blocked with typed effect/occurrence mismatch residuals; the guard is pinned by
`tests/test_cnf_congruence.py::test_cnf4_bridge_rejects_foreign_operation_identity`.

**CNF4 declared-no-op extension (2026-08-11):** The bounded whole-node
`REPLACE` bridge also admits an explicitly typed `DECLARED_NOOP`, but only as
an equal-state evidence row. The exact `OperationOutcomeSubtype.DECLARED_NOOP`
and idempotent `NoOpRecord` are required; no receipt or observed changed path
may be present; before/after state heads and CNF roots must be equal; and the
qualified neutral operation account remains mandatory at the checker boundary.
Tampered no-op witnesses, receipt claims, state heads, changed projections,
and account-free checker requests retain typed residuals. The seam remains
non-authorizing and does not broaden CNF4 to repeal, text-patch, or relocation
families. Production-path coverage is in
`tests/test_cnf_congruence.py`.

**CNF attribute-root determinism guard (2026-08-11):** Mapping convenience
inputs for facet and state-unit attributes are sorted into the typed attribute
sequence before hashing. Reversed insertion order therefore cannot change a
unit hash, nested facet payload, or projection/account root; non-string mapping
keys remain typed errors. The permutation witness is
`tests/test_cnf_foundation.py::test_mapping_attribute_order_is_canonical_at_facet_unit_and_root_levels`.

**CNF2 account-conservation guard (2026-08-11):** The typed
`check_cnf_projection` path now verifies the disposition account's ownership
edges in addition to aggregate population/root equality. Every unit-scoped
residual and every witness must be referenced by exactly one matching
disposition; global context/profile residuals remain account-owned and
unattached. Every projected output must have exactly one matching disposition
and intrinsic output identity. Missing, duplicate, foreign, or unowned rows
emit named `CNF.*_OWNERSHIP_MISMATCH`/reference diagnostics while retaining
the projection/account as evidence. The production-path regression
`tests/test_cnf_foundation.py::test_checker_conserves_witness_residual_and_output_ownership`
mutates witness, residual, and output ownership, and
`test_strict_blocked_projection_retains_conserving_account` confirms strict
blocked projections retain their account without replay authority. This is a
CNF2 conservation check only: it does not infer identity, source selection,
legal equivalence, replay state, or public/schema authority.

**CNF2 adversarial closure (2026-08-11):** The CNF foundation now closes
emitted status/disposition vocabularies and the checker binds every disposition
and unit-scoped residual identity to exactly one selected input unit. Output
conservation is disposition-specific: retained/normalized rows require one
matching output, while collapsed/elided/blocked rows require none. The checker
also re-derives each output payload from the selected typed unit and profile,
checks parent-reference closure and canonical output ordering, and retains
typed failures for tampered payload/parent/order rows. Production-path
regressions are
`tests/test_cnf_foundation.py::test_checker_binds_disposition_identity_and_status_to_selected_unit`
and
`test_checker_rederives_output_payload_parent_and_order`; strict blocked
account retention remains covered by
`test_strict_blocked_projection_retains_conserving_account`. These checks are
projection/account evidence only and do not infer identity, selection,
authority, replay, or public/schema truth.

**Disposition-proof binding guard (2026-08-11):** The CNF checker now
re-derives the admitted rule family and exact before/after witness commitments
for normalized, structurally collapsed, and explicitly elided rows.  Retained
rows must remain witness-free, and locally blocked rows must retain a unit
residual unless the whole run is blocked by a global context/profile residual.
Coherent aggregate-root recomputation cannot therefore turn a forged rule or
missing witness into a valid projection.  Guard-liveness is pinned by the CNF
foundation checker suite; the seam remains projection/evidence-only and does
not create a selected-state, replay, or authority owner.

**Independent occupancy vocabulary guard (2026-08-11):** The selected-state
adapter validates owner-supplied occupancy against the closed CNF vocabulary,
while the owner-frontier report computes occupancy coverage separately from
intrinsic identity coverage.  A complete identity join with malformed
occupancy remains `PARTIAL` and emits the occupancy-specific blocker.  The
owner-frontier check is total for malformed restored carriers as well: values
that are not exact strings (including unhashable values) remain an occupancy
blocker and can never fall back to the identity status.  The
production witnesses are
`tests/test_cnf_selected_state_adapter.py::test_identity_binding_rejects_unknown_occupancy_vocabulary`
and
`tests/test_cnf_owner_frontier.py::test_owner_frontier_qualifies_occupancy_independently_from_identity`.
The malformed-carrier witness is
`tests/test_cnf_owner_frontier.py::test_owner_frontier_rejects_unhashable_occupancy_without_identity_fallback`.

**Independent-check result commitment guard (2026-08-11):** The CNF checker
now commits its typed status/issues/root tuple in a non-authorizing
`result_root`; the public adapter re-derives that commitment before consuming
any checker status.  A stale result is `INVALID` evidence, including when the
tampered status would otherwise be mapped to a conservative blocker.  The
production witness is
`tests/test_cnf_checker.py::test_public_adapter_rejects_stale_independent_check_result_root`.

**Foundation-check report commitment guard (2026-08-11):** The local
`check_cnf_projection` report now commits its exact status, issue population,
and recomputed account root in a checker-owned `result_root`.  Its `valid`
predicate requires an empty issue population and a matching commitment, so a
post-construction status mutation cannot turn an invalid report into positive
evidence.  The production-path witness is
`tests/test_cnf_foundation.py::test_checker_report_commitment_rejects_post_construction_status_tamper`.
This closes a local report-accounting gap only; it does not add selected-state,
identity, source, replay, authority, or public-schema ownership.

# Canonical Normative Form — Integration and Delegation Plan

## 1. Decision

LawVM should incorporate a deliberately narrow canonical normative form (CNF)
as a profile-indexed, total, read-only projection of an already selected and
typed legal state. Its purpose is reproducible comparison, caching, independent
checking, and operation-congruence evidence. It does not choose a source,
interpret prose, repair replay, hide uncertainty, or define legal equivalence.

The canonical result is not a bare tree:

```text
selected typed legal-state context
  -> canonical projection
  + exact retained/normalized/elided/collapsed/blocked account
  + witnesses, residuals, coverage, profile, and input commitments
```

There is no context-free "the CNF". Equality is always under an exact profile,
jurisdiction/frontend contract, as-of and applicability context, selected
source/branch/account heads, and supported feature set.

## 2. Current owners and boundaries

- `src/lawvm/semantic/model.py`, `semantic/diff.py`, `semantic/projection.py`,
  core comparison modules, and frontend projection code own existing semantic
  and review surfaces;
- `src/lawvm/core/comparison_normalization.py` owns deliberately lossy
  oracle-comparison normalization, not normative legal-state equivalence;
- `src/lawvm/core/ir.py`, `timeline*.py`, materialization, occupancy, and
  lineage owners supply typed legal state and provision identity;
- `src/lawvm/substrate/canonical_json.py` and `roots.py` own canonical encoding
  and domain-separated commitments, not the semantics of a CNF profile;
- `src/lawvm/core/projection_rederivation_audit.py` owns the rule that a
  projection must be reproducible from committed dossier inputs;
- `src/lawvm/core/ctsf.py`, `ctsf_admission_gate.py`, `ctsf_gate.py`,
  `ctsf_state_index.py`, `ctsf_residual_report.py`, and `ctsf_rules.py` are the
  existing constructive canonicalization/commensurability stack. CNF must
  become its explicitly versioned successor or a bounded shadow profile, never
  a rival canonicalizer;
- the selection/certification owner supplies the exact selected source and
  temporal/branch context; CNF cannot silently select one;
- canonical-operation, receipt, mutation-proof, and transition-account owners
  supply admitted operations and state deltas for congruence checks;
- `canonical_intent.py`, `mutation_boundary_proof.py`, `write_receipt.py`,
  `receipt_totality.py`, and promotion-chain transition-account carriers own
  the typed operation/footprint/receipt evidence consumed by congruence;
- frontend parsers own the meaning of jurisdiction-local tables, footnotes,
  definitions, and drafting structures until a shared shape is proven.

The candidate reference node model and evaluator are test-oracle vocabulary.
They cannot become a parallel IR, materializer, or replay kernel.

Unknown content defaults to a typed blocking residual. Opaque retention is
allowed only through a named existing typed carrier with profile membership,
witness, and no-positive-equivalence behavior.

## 3. Adopt, adapt, bank, reject

| Candidate design | Disposition | LawVM interpretation |
|---|---|---|
| Constructive whitelist | Adopt | Every input unit is retained, normalized by a named rule, structurally collapsed with proof, explicitly elided, or blocked. |
| Separate state/CNF/account roots | Adopt | Domain-separated commitments bind input state, output projection, and total transformation account. |
| Exact witnesses, residuals, and coverage | Adopt | Equality is qualified by complete ownership, not merely equal rendered text. |
| Profile- and context-indexed equality | Adopt | Profile, frontend/jurisdiction, temporal/applicability, branch, source policy, and account heads are equality inputs. |
| Operation congruence | Adopt | For admitted operations, canonicalize-after-replay must agree with an independently accounted canonical-state transition. |
| Unsafe counterexample suite | Adopt | Repeal, scope, modality, negation, definitions, cross-references, tables, notes, and lineage changes must remain distinguishable unless a typed rule proves otherwise. |
| Normative tables/footnotes | Adopt principle | Preserve them when the frontend supplies typed, addressable legal-state objects; otherwise block or retain opaque structure. |
| Punctuation/whitespace/ordinal normalization | Adapt narrowly | Only profile-owned, witness-bearing rules with negative tests; comparison normalizers are not imported wholesale. |
| Occupancy and tombstones | Adapt | Consume typed core status and lineage; never infer deletion from missing/rendered text. |
| Public CNF schema/hash profile | Bank | Freeze after two frontends, independent reproduction, migration readers, and owner approval. |
| Broad equivalence profiles | Bank | Add only from proved use cases; no generic semantic-equivalence switch. |
| Morphological or language-aware canonicalization | Bank | Frontend/overlay evidence first; external analyzers never enter the deterministic spine. |
| Candidate positional node ids | Reject | Position, row number, traversal order, and `expr#N` counters are not legal identity. |
| Raw-text repeal/scope/action inference | Reject | Violates the typed-waist and representation-regression rules. |
| CNF as source, legal state, or authority | Reject | It is a re-derivable projection/account only. |
| Oracle normalization promoted to semantics | Reject | Oracle/rendering similarity cannot authorize elision or state mutation. |
| One digest as proof of legal equivalence | Reject | A digest proves equality only under the exact admitted profile/context/account. |

## 4. Identity, context, and accounting decisions

### 4.1 Input identity

Bind a CNF run to the selected legal-state root and the exact selection,
source-policy, temporal, applicability, branch/authority, schema, and account
heads that produced it. Re-projecting an equal-looking state under an advanced
history head is not exact current equality.

### 4.2 Node identity

Use intrinsic, versioned entity/incarnation identities from the legal-state and
lineage owners. Addresses remain locators. A CNF must not invent identity from
tree position, labels alone, rendered order, or canonical traversal order. If
the input lacks stable identity, emit a blocking residual rather than a stable-
looking synthetic key.

### 4.3 Transformation account

Each input unit has exactly one primary disposition:

```text
retained | normalized | structurally_collapsed | explicitly_elided | blocked
```

Each non-retained disposition carries a stable rule id, before/after or removed
commitment, affected intrinsic identities, legal/source reason, exact witness,
strict behavior, and profile membership. Secondary observations may annotate a
unit but cannot make ownership ambiguous.

### 4.4 Equality vocabulary

Keep distinct:

- byte equality;
- canonical-encoding equality;
- same-profile CNF equality with complete accounts;
- operation-congruent equality for the admitted operation family;
- profile-relative observational equivalence;
- unresolved or blocked comparison.

No top-level `equivalent=True` may erase which relation was proved.

## 5. Work stages

### CNF0 — CTSF predecessor, normalization, projection, identity, and consumer census

Inventory all current comparison normalization, render cleaning, semantic
projection, structural collapse, whitespace/punctuation handling, table/note
handling, canonical serialization, state hashing, and equality/cache consumers.
For each rule, record phase/plane, input owner, output owner, lossiness,
witness/finding, strict behavior, and whether later code treats it semantically.

Produce a conflict matrix identifying representation regressions and any
comparison-only rule currently able to influence replay, identity, selection,
or public claims. Decide the first real consumer and the narrowest useful
profile before adding carriers.

Audit CTSF as the predecessor: its constructive whitelist and admission gates
are reusable evidence, but surface-derived occupancy, `kind:label` identity,
dynamic residual lookup, and equality that ignores residual/elision metadata are
not safe CNF semantics. Ratify whether CNF is the CTSF successor (preferred), a
versioned replacement, or a bounded non-semantic projection, and name the
deletion trigger for duplicate canonicalization code.

Stop if the proposed consumer merely wants better oracle overlap, or if no
typed selected-state input exists at its seam.

### CNF1 — Read-only selected-state adapter

Build a narrow adapter from the existing selected/materialized legal-state
owner. It must bind the complete context and expose intrinsic node identity,
typed structure/facets, occupancy/tombstone, lineage, text payload, and typed
frontend extensions without reparsing source or rendered text.

The current adapter seam consumes an immutable ``IRNode`` tree plus explicit,
caller-owned ``CNFNodeIdentityBinding`` rows and lowers only the tree's typed
kind/label/text/children and canonical attributes into the existing
``CNFStateUnit`` input waist. Missing, duplicate, orphan, or malformed joins
force a typed blocking result; source ``eId``/``id`` values are retained only
as locator witnesses beside an owner binding. This qualifies the adapter
contract and synthetic end-to-end path, not a positive FI/UK corpus claim:
current FI/UK replay products do not yet expose complete versioned intrinsic
identity and occupancy bindings at this seam, so their qualification remains
blocked rather than inferred. ``cnf_selected_state_qualification.py`` owns the
observation-only qualification report: it accepts typed owner evidence,
re-runs the adapter, and emits ``CNF.QUALIFICATION_*`` blockers carrying the
missing fields and join contract. The real FI path is pinned by
``tests/test_cnf_selected_state_adapter.py::test_real_fi_materialized_product_reports_missing_identity_owner``;
it supplies the actual materialized tree, ``IdentityLedger``, and timeline rows
and proves that those existing owners still do not satisfy the join.
``cnf_replay_dossier.py`` now provides the bounded replay-product preflight:
it commits a structural IR witness while keeping it distinct from a legal-state
root, accepts only owner-supplied selected-state/context/account-head roots, and
reports missing FI prerequisites without fabricating defaults. The real FI
``2009/953`` dossier guard is pinned by
``tests/test_cnf_replay_dossier.py::test_real_fi_replay_product_reports_exact_cnf_prerequisites``.
The FI-side ``replay_result_to_cnf_dossier`` adapter is the production-path
owner for this preflight; it consumes ``ReplayResult.products`` directly and
leaves unavailable identity/occupancy and account-head fields absent.
The bounded ``core/cnf_owner_frontier.py`` join is a companion preflight for
both FI and UK: it reports identity, occupancy, selected-state-root, and
account-head owner status separately, while retaining migration/timeline and
rendered-label/eId/text surfaces as evidence-only. The UK adapter consumes the
immutable ``UKReplayExecutor`` fold result and does not synthesize a wrapper
for the supplements compartment. A frontier report is never a CNF result and
never supplies a missing root or schema.

Unsupported input becomes a typed blocking residual by default. Opaque/
addressable retention is admitted only through a named existing carrier. The
adapter neither changes IR nor becomes a second semantic tree. A round-trip/
re-derivation audit proves every adapter field comes from a committed owner.

### CNF2 — Total canonicalization account

Implement the constructive disposition account before implementing useful
lossy rules. Validate exact input population coverage, no duplicate ownership,
no missing descendants, root/reference closure, deterministic ordering, and
domain-separated state/CNF/account commitments.

An incomplete or blocked account may produce a diagnostic/account commitment,
but not a positive CNF-equivalence claim. Strict mode rejects all blocking
residuals while preserving the account and offending unit witness.

### CNF3 — First conservative profile

Qualify a minimal profile, initially limited to transformations whose safety is
structurally or textually exact and independently testable, such as:

- Unicode normalization and line-ending normalization under a CNF rule and
  profile; `canonical_json.py` is encoding normalization only, not semantic CNF;
- deterministic serialization and ordering that do not change legal order;
- bounded whitespace normalization in explicitly non-semantic positions;
- redundant structural wrappers only when typed parent/child identity,
  ordering, addressing, and legal facets are preserved;
- repeated presentation ordinals only when a frontend-owned typed field proves
  the text is a duplicate rendering, not operative content.

Tables, footnotes, notes, definitions, formulas, schedules/annexes, headings,
language variants, cross-references, and unknown extensions are retained by
default. A profile rule is added only with a rule id, positive/negative source
witnesses, mutation summary, strict behavior, and full production-path test.

### CNF4 — Operation-congruence harness

For one closed, phase-admitted canonical-operation family at a time (never an
`ExecutionAuthorization` flag or CNF-carried capability),
compare two independently accounted paths:

```text
canonicalize(replay(selected_state, operation))
    == accounted_canonical_transition(
           canonicalize(selected_state),
           closed_operation,
           declared/observed footprints,
       )
```

The second path may inspect typed operation, state, receipts, and footprints
from the named operation/mutation-boundary owners; it may not call replay,
resolve targets, infer lifecycle, or reconstruct semantics from source prose. A mismatch is a
typed congruence residual, never an excuse to change replay or normalize away
the difference. Start with exact whole-node replace/insert/repeal and only
expand with the canonical-operation plan.

### CNF5 — FI qualification and unsafe negatives

Run a real FI vertical from source selection through materialization, CNF,
account, independent re-derivation, and at least one admitted operation. Include
real witnesses with headings, nested lists, tables or footnotes when present,
definitions, cross-references, repeal/reinsert, relocation/renumbering, and
language variants.

Build an attack corpus where tiny surface changes alter scope, negation,
modality, dates, amounts, exceptions, definition boundaries, table coordinates,
or identity. The profile must preserve or block every such distinction.

### CNF6 — Second-frontend falsification

Qualify a materially different frontend, preferably UK because its schedules,
extent/application, nested structures, notes, and source shapes stress the FI
assumptions. Frontend-local typed structures remain local extensions until a
shared owner is proven. A failing second frontend narrows the profile; it does
not justify flattening the source language into a generic ontology.

### CNF7 — Independent checker and claim integration

Extend `substrate/checker.py` or add a dedicated CNF checker with a named
independently supplied expected input universe. It validates input commitments, context/profile identity,
total disposition ownership, root/reference closure, deterministic output,
blocked status, and qualified operation congruence without importing the
canonicalizer implementation.

Public claims may report exact checker results and lifecycle/currentness under
the public-claim plan. They must not translate a matching CNF digest into source
authenticity, replay correctness, legal equivalence outside the profile, or
current authority. The real FI replay-dossier seam is wired only as a
context-bound blocker dependency; dossier qualification alone remains
`NOT_COMPUTED` until this independent checker owner supplies a result.

### CNF8 — Consumer migration and possible schema freeze

The first consumer is the CTSF telemetry/admission/comparison family and its
re-derivation gates. Confirm the target repro at node/eID level before broad
comparison, then migrate one consumer at a time: prove its old comparison/cache meaning, shadow
new results, classify every disagreement, switch only within the qualified
profile, and delete superseded semantic reads. Oracle comparison may consume a
CNF projection but remains adjudication/projection, never its authority source.

Consider a public schema only after FI and a second frontend pass independent
vectors; old roots have versioned readers/crosswalks; all rules have stable ids;
unsupported families are explicit; benchmark cost is bounded; and an owner
ratifies profile compatibility, migration, and deprecation policy.

## 6. Scaffold controls

| Scaffold | Stop | Bank | Parity/replacement | Delete |
|---|---|---|---|---|
| Candidate reference canonicalizer | Needs a second semantic tree/replay or raw-text inference | Preserve vectors and unsafe examples | Production adapter/account reproduce qualified results and failures | Keep only independent fixtures; remove executable production dependency |
| Selected-state adapter | Starts owning identity, selection, occupancy, or lineage | Preserve unresolved extension rows | Every field re-derives from a committed owner | Collapse into maintained projection seam or delete after owner API exists |
| Shadow consumer | Uses CNF mismatch to mutate replay or maximize oracle score | Preserve classified disagreements | Exact agreement within declared profile/context | Remove old semantic path after migration; keep comparison fixture |
| Early profile/root | A new rule is added chiefly to make tests self-confirming | Bank rule proposals as residual cases | Two frontends and independent checker reproduce vectors | Version or discard; never silently alter a published profile |
| CTSF predecessor/shadow | It becomes a rival replay-adjacent canonicalizer or trusts surface occupancy | Bank safe fixtures/gates and unsafe residual cases | CNF successor reproduces qualified CTSF control pairs and fixes unsafe semantics | Delete duplicate semantic reads only after every CTSF consumer migrates |
| Independent checker | It calls the production canonicalizer or trusts a producer root | Preserve mutated-pack attacks and unresolved universes | Separate checker reproduces roots/dispositions from primitive inputs | Retire only after a registered maintained checker seam replaces it |
| Congruence harness | It edits operation meaning, replay, tree ops, or timelines to make equality pass | Bank mismatches as typed residuals | Accounted transition agrees for qualified families | Remove shadow path only after full-corpus guard-liveness parity |
| Typed opaque carrier | It becomes a generic untyped escape hatch or positive-equivalence source | Retain blocking residuals and profile/version proposals | Existing typed carrier proves rederivation and no-positive-equivalence | Delete proposal after named owner supports the structure |

## 7. Delegation map

All lanes pin the same exact base commit. Independent lanes use separate
worktrees; profile/root, operation, and consumer changes merge serially.

| Lane | Owned region | Forbidden region | Deliverable |
|---|---|---|---|
| CNF-A census/adjudication | normalization/projection/consumer inventory and profile decision | production normalization | owner matrix and narrow first-use case |
| CNF-B adapter/identity | read-only selected-state projection and crosswalk | IR mutation, selection, replay, frontend parsing | intrinsic, re-derivable input waist |
| CNF-C account/profile | total disposition account and one conservative profile | authority, source policy, oracle rewriting | canonical projection plus roots/residuals |
| CNF-D congruence | operation/account/checker harness | operation meaning, replay implementation | independent congruence evidence |
| CNF-E FI witness | real FI qualification and unsafe corpus | shared identity/profile changes | production-path evidence |
| CNF-F second frontend | UK or another structurally distinct frontend | generic core promotion without cross-frontend proof | falsification and local-extension report |
| CNF-G consumer migration | one cache/comparison/public consumer | replay/selection repair | shadow parity and deletion record |
| CNF-R adversarial review | read-only plane/identity/unsafe-elision audit | writes | convergence and reliance verdict |

One writer owns the adapter/account/profile modules and hash-domain changes;
those changes merge serially with source-account hash/identity work in the
source-correction plan. CNF-B and CNF-C do not both edit identity/profile/root
carriers.
Operation/replay, FI apply, source selection, and public claims remain separate,
serialized writer regions. Frontend lanes supply typed fixtures and extensions;
they cannot weaken the shared profile to make a corpus case pass.

## 8. Test and evidence matrix

Required tests include:

1. exact population conservation for empty, leaf, nested, table, note, and
   unknown-extension inputs;
2. duplicate disposition, missing unit, orphan reference, hidden active
   descendant, and malformed structural-collapse rejection;
3. input-order/hash-seed determinism and domain separation among input,
   projection, account, profile, and context roots;
4. intrinsic identity stability under traversal/reordering and rejection of
   positional/label-only/synthetic identities;
5. exact profile/context mismatch: as-of, applicability, language, branch,
   selected source, schema, dependency/account head, and history-advanced ABA;
6. per-rule positive, nearby negative, strict, witness, and no-leak tests;
7. preservation/blocking of scope, negation, modality, dates, amounts,
   exceptions, definitions, references, headings, tables, notes, and lineage;
8. typed repeal/tombstone versus absent text; active descendants may never be
   hidden by parent rendering;
9. full production-path guard-liveness from selected state through public
   consumer/checker;
10. operation congruence for admitted replace/insert/repeal and rejection for
    unsupported, failed, ambiguous, or footprint-incomplete operations;
11. mutated input/output/account/witness/profile roots and checker-independence
    attacks;
12. FI real-corpus and structurally different second-frontend regressions;
13. comparison-normalizer and oracle text cannot authorize a CNF rule;
14. CTSF residual/elision metadata participates in account equality and its
    surface occupancy/`kind:label` identity attacks remain blocked;
15. performance profile for single-statute projection and repeated identity/
    reference lookups without dropping residuals or findings.

## 9. Cross-plan dependencies and escalation

- Source manifestation/correction supplies stable source/revision and selected-
  source context commitments.
- Finite selection supplies the exact selected legal-state/branch/as-of context.
- Canonical operation supplies closed operations, footprints, outcomes, and
  transition accounts for congruence.
- Authority/finality supplies verified status only after independent checking;
  CNF itself never grants admission.
- Public claims consume the profile-qualified checker result and exact context.

Owner adjudication is required for the first consumer/profile, intrinsic node
identity gaps, typed treatment of tables/footnotes/definitions, legal-order
serialization, safe-elision rule families, equality vocabulary, operation-
congruence coverage, hash domains, public schema freeze, and compatibility
policy. Missing typed support narrows the profile or blocks the result.

## 10. Definition of done

CNF integration is done when a single read-only projection consumes the selected
typed legal state; every input unit has an exact disposition and witness;
the FI/UK owner-frontier join independently distinguishes intrinsic identity,
occupancy, selected-state-root, and account-head ownership and preserves
address/label/text evidence as non-authorizing blockers;
profile/context/roots are explicit and independently checkable; identity is
intrinsic; blocking residuals cannot yield positive equivalence; unsafe legal
distinctions remain visible; admitted operations satisfy independently checked
congruence; FI and a structurally different frontend pass; at least one real
consumer migrates with classified parity; superseded semantics have deletion
triggers; and no CNF artifact becomes source truth, replay authority, or a
context-free claim of legal equivalence.
