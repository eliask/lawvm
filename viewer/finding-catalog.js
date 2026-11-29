// Auto-generated from lawvm.core.observation_registry.FINDING_REGISTRY.
// Do not edit by hand — regenerate via
//   uv run python scripts/generate_viewer_finding_catalog.py
// or the matching registry ratchet test.
window.LAWVM_FINDING_CATALOG = {
  "count": 442,
  "findings": {
    "APPLY.ATOMIC_SUBSECTION_RELABEL_EXPIRED_TERMINAL_CONSUMED": {
      "description": "an atomic subsection relabel consumed one occupied terminal slot whose exact typed replay-history owner had expired",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "apply_typed_dispatch",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED": {
      "description": "an exact same-parent subsection relabel wave failed typed preflight; every member was withheld before mutation",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.CHAPTER_MEMBERSHIP_MIGRATION": {
      "description": "existing flat section was moved into a source-declared chapter introduced by the same amendment",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "replay_apply",
      "role": "observation"
    },
    "APPLY.CHAPTER_MEMBERSHIP_RESIDUAL": {
      "description": "a source-declared chapter-membership or move candidate was withheld because its destination scope or source occurrence was not uniquely bound",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "chapter_seed",
      "phase": "replay_apply",
      "role": "obligation"
    },
    "APPLY.CONTAINER_CHILD_SNAPSHOT_OWNED_BY_RENUMBER": {
      "description": "omission-only container child was retained as non-authoritative source context because an exact same-source renumber owns its destination",
      "enforcement": "info",
      "family": "audit",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.EFFECT_LIFECYCLE_TARGET_UNRESOLVED": {
      "description": "effect lifecycle event names a target instrument or source witness but no executable target effect was resolved",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "effect_lifecycle",
      "role": "obligation"
    },
    "APPLY.FAILED_OPERATION": {
      "description": "one or more operations failed deterministically",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "compile_result",
      "phase": "apply",
      "role": "obligation"
    },
    "APPLY.FAILED_OPERATION_GOVERNED_BY_PARENT_SNAPSHOT": {
      "description": "descendant apply failure suppressed because a same-source parent snapshot owns the descendant payload",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.FAILED_OPERATION_GOVERNED_BY_RESTRUCTURE_DEFERRED_TARGET": {
      "description": "apply failure suppressed because an exact restructure-plan deferred target already owns the old-frame miss",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.FAILED_OPERATION_GOVERNED_BY_SAME_WAVE_MIGRATION": {
      "description": "apply failure suppressed because an exact same-wave migration resolves the old-frame target",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.FAILED_OPERATION_GOVERNED_BY_SOURCE_CHAIN_GAP": {
      "description": "apply failure suppressed because a recodification source-chain gap already owns the missing target",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.FAILED_OPERATION_GOVERNED_BY_TIMELINE_SNAPSHOT": {
      "description": "apply failure suppressed because an exact same-source timeline snapshot owns the target state",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.FALLBACK_WHOLE_SECTION_REPLACE": {
      "description": "fallback whole-section replace was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "apply",
      "role": "obligation"
    },
    "APPLY.FI_OCCUPANCY_NAMED_EXCEPTION_RECEIPT": {
      "description": "strict-mode FI occupancy policy accepted a named exception with its exact slot, rule, payload, and temporal proof witness",
      "enforcement": "info",
      "family": "audit",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.FI_OCCUPANCY_POLICY_UNRESOLVED": {
      "description": "strict-mode FI occupancy policy evaluation remains unresolved, including missing typed intent or an unclosed jurisdiction-local exception family",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.GRANULARITY_ESCALATION_AT_OP": {
      "description": "strict granularity gate: a descendant-granularity op resolved to its host whole-unit with no descendant slot, escalating to overwrite the host",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.INTENT_COMPAT_MISMATCH": {
      "description": "typed canonical intent disagreed with the late-waist compatibility mirror",
      "enforcement": "warn",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE": {
      "description": "an unscoped kumotaan selector resolved through a unique live section-label match",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "kumotaan_scope_admission",
      "phase": "replay_apply",
      "role": "observation"
    },
    "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE_STRICT_REJECTED": {
      "description": "strict profile rejected an unscoped kumotaan selector resolved only by a unique live label",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "kumotaan_scope_admission",
      "phase": "replay_apply",
      "role": "obligation"
    },
    "APPLY.KUMOTAAN_SOURCE_DATE_INVALID": {
      "description": "uncovered kumotaan recovery was withheld because the source enactment date is not ISO-formatted",
      "enforcement": "hard_fail",
      "family": "source_pathology",
      "owner": "kumotaan_scope_admission",
      "phase": "replay_apply",
      "role": "obligation"
    },
    "APPLY.LEGACY_DISPATCH_FALLBACK": {
      "description": "operation fell back to field-based dispatch due to missing or unhandled intent",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "obligation"
    },
    "APPLY.METADATA_ATTRIBUTION_CORRECTED_BY_ATTESTATION": {
      "description": "metadata attribution corrected by provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "APPLY.META_REPEAL_EFFECT_RECORDED": {
      "description": "meta-repeal of a prior amending instrument was recorded as an effect-lifecycle relation",
      "enforcement": "warn",
      "family": "audit",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.META_REPEAL_EFFECT_UNRESOLVED": {
      "description": "meta-repeal targeted a prior amending instrument/effect but no target effect could be deterministically identified",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "APPLY.MOVE_SKIP": {
      "description": "restructure-plan move was skipped for a governed reason without mutating replay state",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "restructure_plan",
      "role": "observation"
    },
    "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP": {
      "description": "quirks-mode accounting for a per-op mutation-boundary escape (same condition as APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP, recorded not blocked)",
      "enforcement": "warn",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP": {
      "description": "per-op mutation-boundary REJECT: an op's changed paths are not a subset of its target plus declared migration/recovery/editorial-projection boundary",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.OCCUPANCY_POLICY_GOVERNED_BY_TIMELINE_SNAPSHOT": {
      "description": "occupancy-policy violation suppressed because source text authorizes replacing a repealed section and an exact same-source timeline snapshot owns the target state",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.OCCUPANCY_POLICY_VIOLATION": {
      "description": "typed occupancy contract rejected the current target occupancy",
      "enforcement": "warn",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT": {
      "description": "temporary insert whose bounded in-force window can be represented without a permanent occupancy violation",
      "enforcement": "info",
      "family": "audit",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.OCCUPANCY_TRANSITION_BLOCKED": {
      "description": "strict-mode occupancy gate: a state-mutating op attempted an invalid (action, from->to) occupancy transition",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.OCCUPANCY_TRANSITION_OBSERVED": {
      "description": "a state-mutating op attempted an invalid (action, from-occupancy) occupancy transition (the same condition as APPLY.OCCUPANCY_TRANSITION_BLOCKED, observed not blocked); surfaced as a non-blocking observation in the universal apply-seam observe lane (the LS-03 guard-liveness witness), never promoted to authority",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.OPERATION_CLOSURE_OBSERVED": {
      "description": "observe-mode canonical-operation closure residual: an incomplete typed operation remains visible without being promoted to replay authority",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.OPERATION_CLOSURE_REQUIRED": {
      "description": "strict canonical-operation closure gate: a typed operation lacks a family-required field or identity witness and is blocked before replay",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.OPERATION_FOOTPRINT_OBSERVED": {
      "description": "observe-mode declared-vs-observed operation footprint residual: the independent write-path comparison is incomplete or violated",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.OPERATION_FOOTPRINT_REQUIRED": {
      "description": "strict declared-vs-observed operation footprint gate: the independent write paths do not prove the typed footprint",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.OPERATION_IDENTITY_AMBIGUOUS": {
      "description": "an operation population carried a missing or duplicated op_id; every such occurrence, and every participant of a same-moment conflict containing one, was withheld before ordering so no receipt, join or precedence claim keys on an ambiguous identity",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "op_ordering",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.OP_SKIPPED_WITNESSED": {
      "description": "An applyResolvedOp path emitted outcome=\"skipped\" with a reason_code naming the specific skip site (source_not_found, destination_exists, container_op_returned_none, …). The findings ledger carries the witness so the audit is total (AGENTS.md §1.8); the disposition tracking the apply-mutation event stays APPLIED but the skip is no longer silent.",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "apply_typed_dispatch",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.PAYLOAD_SMUGGLING_AT_OP": {
      "description": "payload-smuggling closure: a descendant-claiming op resolved to its bare host unit with no descendant step (could touch the unclaimed parent container)",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.PENDING_AMENDMENT_COMPOSED_ON_PROCESSED_TARGET": {
      "description": "pending amendment-of-amendment was composed onto an already-processed target amendment in the same replay chain",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.PENDING_AMENDMENT_CROSS_ACT_TARGET_MISMATCH": {
      "description": "a source-qualified cross-act commencement candidate disagreed with the acquisition route target and was retained only in a blocking finding without execution authority",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "APPLY.PENDING_AMENDMENT_EFFECT_UNRESOLVED": {
      "description": "pending amendment-of-amendment named a prior amending instrument/effect that could not be deterministically resolved",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "APPLY.PHASE_LOCAL_ADMISSION_OBSERVED": {
      "description": "a state-mutating op reached apply without an admitted exact-subject, exact-state phase-local decision; surfaced as an explicit migration residual and never treated as replay authority",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.PHASE_LOCAL_ADMISSION_REQUIRED": {
      "description": "a state-mutating op reached apply without a decision from the profile's exact-subject, exact-state phase-local admission validator; the candidate is rejected before return",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.RECEIPT_BOUND_PREFIX_OF_LANDED": {
      "description": "receipt bound_target_path is a strict prefix of landed_primary_path (or vice versa); authorized under the receipt_prefix_equivalence rule (family presentation_cleanup) with the bound/landed pair preserved as the audit witness. Benign-by-relation-shape: the undeclared-touch cross-check (no_blocking_apply_finding in assess_apply_outcome_consistency) remains the load-bearing independent witness; a dirty cross-check still refuses authorization despite the prefix relation",
      "enforcement": "warn",
      "family": "audit",
      "owner": "grafter",
      "phase": "apply_replay_authorization",
      "role": "observation"
    },
    "APPLY.RECEIPT_TOTALITY_OBSERVED": {
      "description": "the landed-writes <-> receipts bijection is broken (a landed write with no WriteReceipt while the profile emits receipts, or a WriteReceipt with no landed write); surfaced as a non-blocking observation in the universal apply-seam observe lane (the receipt-totality witness), never promoted to authority",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.RECEIPT_TOTALITY_REQUIRED": {
      "description": "strict receipt-totality contract: the landed-writes <-> receipts bijection is broken (a landed write with no WriteReceipt, or a WriteReceipt with no landed write)",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.RECOVERED_OP_OBSERVED": {
      "description": "a state-mutating op landed through the universal apply seam whose typed provenance is NOT admitted under its profile's acceptance mode (a recovered/guessed op a strict consumer would refuse); surfaced as a non-blocking observation in the seam observe lane (the AM-01 provenance-acceptance witness), never promoted to authority",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.RECOVERED_OP_REJECTED_IN_STRICT": {
      "description": "typed acceptance gate: a strict profile rejected a Recovered (guessed) op via mode_for/admits over its OpProvenance, so a certified/strict claim rests only on grammar-recognized (Parsed) ops",
      "enforcement": "hard_fail",
      "family": "recovery",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.RECOVERY_ALLOWANCE_REJECTED": {
      "description": "a recovery path/rule allowance was malformed, unregistered, or carried through the legacy unpaired carrier",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.REF_TARGET_CORRECTED_BY_ATTESTATION": {
      "description": "ref target corrected by provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "APPLY.RELABEL_MIGRATION_LEDGER_LOOKUP": {
      "description": "restructure-plan relabel resolved an amendment-frame target via prior migration lineage",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "restructure_plan",
      "role": "observation"
    },
    "APPLY.RELABEL_SKIP": {
      "description": "restructure-plan relabel was skipped for a governed reason without mutating replay state",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "restructure_plan",
      "role": "observation"
    },
    "APPLY.RELABEL_SKIPPED": {
      "description": "typed relabel intent was skipped for a governed reason without mutating replay state",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "obligation"
    },
    "APPLY.RELABEL_STRUCTURAL_LABEL_ALIAS_LOOKUP": {
      "description": "restructure-plan relabel resolved an amendment-frame target via Finland structural-label normalization",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "restructure_plan",
      "role": "observation"
    },
    "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION": {
      "description": "replay product invariant violated",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "compile_result",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.REPLAY_UNDECLARED_TREE_TOUCH": {
      "description": "passive observed-vs-declared cross-check saw a changed tree path the op's mutation events do not declare",
      "enforcement": "info",
      "family": "audit",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.RESOLVED_OP_AUDIT": {
      "description": "replay recorded whether a resolved operation applied, failed, or required no apply pass",
      "enforcement": "info",
      "family": "audit",
      "owner": "apply_resolved_op",
      "phase": "replay_apply",
      "role": "observation"
    },
    "APPLY.RESOLVER_BINDING_CONTRACT_ERROR": {
      "description": "apply-time target resolver binding instrumentation violated its contract",
      "enforcement": "warn",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.RESTRUCTURE_PLAN_OP_DEFERRED": {
      "description": "restructure-plan op was explicitly deferred to the ordinary leaf/subtree replay path",
      "enforcement": "warn",
      "family": "audit",
      "owner": "grafter",
      "phase": "restructure_plan",
      "role": "observation"
    },
    "APPLY.SAME_WAVE_MIGRATION_REBASE": {
      "description": "section-path resolution followed a same-wave migration event to the current address",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.SAME_WAVE_SHIFTED_SUBSECTION_REPEAL_TARGET": {
      "description": "subsection repeal target followed a same-amendment insert shift witnessed by a renumber destination",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "apply_ops_executor",
      "phase": "replay_apply",
      "role": "observation"
    },
    "APPLY.SCOPE_CONFIDENCE_EVIDENCE_AT_OP": {
      "description": "scope-confidence evidence: a no-recovery state-mutating op carried its canonical LegalOperation target unchanged to the landed-write seam; evidence-only and never replay authority",
      "enforcement": "info",
      "family": "audit",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.SCOPE_CONFIDENCE_GLOBAL_FALLBACK": {
      "description": "section-path resolution fell back to a live unique match after scoped lookup failed",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "apply_op",
      "role": "observation"
    },
    "APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP": {
      "description": "scope-confidence totality: a state-mutating op landed with no typed ScopeConfidence witness and remains an owner/reason-typed residual",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.SOURCE_CORRECTED_BY_PATCH": {
      "description": "source corrected by corrigendum patch",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "compile_result",
      "phase": "apply",
      "role": "obligation"
    },
    "APPLY.SOURCE_CORRECTION_DIGEST_DRIFT": {
      "description": "source bytes changed under correction with no owning patch op",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "APPLY.SOURCE_INCOMPLETE": {
      "description": "source data incomplete",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "compile_result",
      "phase": "scan",
      "role": "obligation"
    },
    "APPLY.SOURCE_PATHOLOGY_DETECTED": {
      "description": "source pathology detected during compilation",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "compile_result",
      "phase": "elaborate",
      "role": "obligation"
    },
    "APPLY.STRICT_REJECTED_CORRIGENDUM_PATCH": {
      "description": "named amendment-source correction rejected by strict profile; raw source retained",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "APPLY.STRICT_REJECTED_UNCOVERED_BODY": {
      "description": "uncovered body recovery rejected by strict profile",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "APPLY.SV_EFFECT_TERMINAL": {
      "description": "FI→SV replay accounted for the terminal disposition of every source-backed operation",
      "enforcement": "info",
      "family": "audit",
      "owner": "fi_sv_effect_terminal",
      "phase": "replay_apply",
      "role": "observation"
    },
    "APPLY.SV_EFFECT_TERMINAL_COVERAGE": {
      "description": "FI→SV replay proved the source-occurrence, rejection, and orphan-audit partitions closed exactly once",
      "enforcement": "info",
      "family": "audit",
      "owner": "fi_sv_effect_terminal",
      "phase": "replay_apply",
      "role": "observation"
    },
    "APPLY.TREE_INVARIANT_VIOLATION": {
      "description": "tree structural invariant violated",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "compile_result",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.UNCOVERED_BODY_BODY_PAIRING_GUARD": {
      "description": "uncovered-body recovery skipped a section because body-pairing marked it foreign, unmatched, or repeal-claimed",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_CANDIDATE_AUDIT": {
      "description": "uncovered-body recovery recorded a per-candidate disposition audit row",
      "enforcement": "info",
      "family": "audit",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_CHAPTER_PAYLOAD_MIXED": {
      "description": "covered chapter payload mixed owned child sections with explicit uncovered-body adoptions",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_CHAPTER_PAYLOAD_OWNED": {
      "description": "uncovered-body recovery skipped a section already owned by a whole-chapter payload claim",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_CROSS_CHAPTER_COLLISION": {
      "description": "uncovered-body recovery skipped a section because the existing target resolves to a different chapter",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_DUPLICATE_CANDIDATE": {
      "description": "uncovered-body recovery skipped a duplicate recovered section candidate",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_FUTURE_REPEAL_SKIP": {
      "description": "uncovered-body recovery skipped a section because a later amendment repeals it",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_MOVED_DESTINATION_MISMATCH": {
      "description": "uncovered-body recovery skipped a section because a move destination binds that label to a different chapter",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_NO_CONTENT_OPS": {
      "description": "uncovered-body recovery skipped a section because PEG had no substantive content operations for that target",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_OMISSION_MERGE_DUPLICATE_LABELS": {
      "description": "uncovered-body recovery skipped a section because omission merge introduced duplicate subsection labels",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_OMISSION_MERGE_FAILED": {
      "description": "uncovered-body recovery skipped a section because omission merge could not produce a safe replacement payload",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_OMISSION_MERGE_LOW_TEXT_RATIO": {
      "description": "uncovered-body recovery skipped a section because omission merge text retention was too low",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_OMISSION_MERGE_MISSING_SCOPE": {
      "description": "uncovered-body recovery skipped a section-level omission merge because no parsed scoped target owned the sparse payload",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_OMISSION_MERGE_WOULD_LOSE_SUBSECTIONS": {
      "description": "uncovered-body recovery skipped a section because omission merge would lose live subsection structure",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_PAST_REPEAL_GUARD": {
      "description": "uncovered-body recovery skipped a repeal-placeholder slot without an explicit restoring insert witness",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_PEG_DESCENDANT_LABEL_COLLISION": {
      "description": "uncovered-body recovery skipped a section whose descendant is already owned by PEG under the same label in another chapter",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_PEG_DESCENDANT_SAME_CHAPTER_OWNED": {
      "description": "uncovered-body recovery skipped a section whose descendant is already owned by PEG in the same chapter",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_PEG_LABEL_COLLISION": {
      "description": "uncovered-body recovery skipped a section already owned by PEG under the same label in another chapter",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_PEG_SAME_CHAPTER_OWNED": {
      "description": "uncovered-body recovery skipped a section already owned by PEG under the same label in the same chapter",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_PREAMBLE_GUARD": {
      "description": "uncovered-body recovery skipped a section because preamble scope did not justify the label",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_RECOVERY": {
      "description": "uncovered body recovery was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "apply",
      "role": "obligation"
    },
    "APPLY.UNCOVERED_BODY_RECOVERY_SKIPPED": {
      "description": "uncovered-body recovery considered a body section candidate but skipped it for a governed reason",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_RELABEL_DESTINATION_OWNED": {
      "description": "uncovered-body recovery skipped a section already owned as an explicit same-wave relabel destination",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_SPECIAL_SUBPROVISION_SCOPE": {
      "description": "uncovered-body recovery skipped a section-level omission merge because the johtolause named only a descriptor-scoped sub-provision",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNCOVERED_BODY_WOULD_LOSE_SUBSECTIONS": {
      "description": "uncovered-body recovery skipped a section because literal adoption would lose live subsection structure",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter_uncovered",
      "phase": "grafter_uncovered",
      "role": "observation"
    },
    "APPLY.UNSTATED_MIGRATION_AT_OP": {
      "description": "unstated-migration closure: a target address-key delta (nominal -> resolved) with no migration/lineage event or typed rekey witness",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.US_CHAR_SPAN_BOUNDARY_FINDING": {
      "description": "observe-mode accounting for a per-op char-span mutation-boundary escape (same condition as APPLY.US_CHAR_SPAN_BOUNDARY_VIOLATION, recorded not blocked)",
      "enforcement": "warn",
      "family": "violation",
      "owner": "us_char_span_boundary_audit",
      "phase": "apply",
      "role": "observation"
    },
    "APPLY.US_CHAR_SPAN_BOUNDARY_VIOLATION": {
      "description": "per-op char-span mutation-boundary REJECT (US §3.4): a US op's edited char span is not a subset of its located target span, or the target could not be located in the section text",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "us_char_span_boundary_audit",
      "phase": "apply",
      "role": "violation"
    },
    "APPLY.WORD_SUBSTITUTION": {
      "description": "word-level text substitution was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "apply",
      "role": "barrier"
    },
    "AUDIT.INVARIANT_COVERAGE_DIVERGENCE": {
      "description": "a per-unit apply-seam invariant (LS-01/EV-05/LS-03/AM-01) or a carrier (conserved wrapper / WriteReceipt / same-moment detector) is enforced or present in one frontend but only observed / off / absent in a sibling, read from real ApplyProfile registrations; surfaced as the typed XP-06 cross-jurisdiction coverage divergence, never promoted to authority",
      "enforcement": "warn",
      "family": "audit",
      "owner": "cross_jurisdiction_parity",
      "phase": "audit",
      "role": "observation"
    },
    "BASE_CROSS_HEADING_HOIST": {
      "description": "base statute source normalization hoisted a standalone cross-heading into the following structural node",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DASH_BULLET_ITEM_CONTINUATION": {
      "description": "base statute source normalization attached a dash-bullet peer as content on the preceding numbered item",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DIGIT_RESET_SPLIT": {
      "description": "base statute source normalization split a digit-reset subparagraph run into a new sibling paragraph",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DOTTED_PARAGRAPH_SUBSECTION_PROMOTION": {
      "description": "base statute source normalization promoted dotted-number paragraph rows into peer subsection moments",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DUPLICATE_DROP": {
      "description": "base statute source normalization dropped a duplicate-labelled structural sibling",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DUPLICATE_NUM_CONTENT_RECOVERED": {
      "description": "base statute source normalization recovered repeated numbered XML labels from agreeing content ordinals and para_N source ids",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DUPLICATE_SIBLING_DROP": {
      "description": "base statute source normalization pruned a later duplicate-labelled sibling from a numbered sequence",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DUPLICATE_SUBNUM_CONTENT_RECOVERED": {
      "description": "base statute source normalization recovered repeated subparagraph XML labels from agreeing hierarchical content ordinals and subpara_N source order",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_DUPLICATE_TAIL_SPLIT": {
      "description": "base statute source normalization lifted duplicated trailing list prose into a new sibling subsection",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_EDITORIAL_STRIP": {
      "description": "base statute source normalization stripped editorial-only source material from the legal tree",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_EMPTY_TRAILING_CHAPTER_ADOPTED": {
      "description": "base statute declares an empty trailing chapter closed too early; trailing flat sections adopted into it",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "base_source_analysis",
      "role": "observation"
    },
    "BASE_EXPRESSION_PAYLOAD_FLAT_ITEM_MARKER": {
      "description": "paired expression payload parsed a contiguous flat item-marker run into typed source-surface paragraph children",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_EXPRESSION_PAYLOAD_NESTED_NUMERIC_SUBSECTION_SPLIT": {
      "description": "paired expression payload exposed a witnessed nested numeric-moment run as typed subsection slots for structural projection",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_EXPRESSION_PAYLOAD_POSITIONAL_LABEL_UNRESOLVED": {
      "description": "paired expression payload retained a source-order paragraph whose positional label was not an intrinsic legal coordinate",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_FORMULA_CONTINUATION_SUBSECTION_FOLD": {
      "description": "Finlex source normalization folded a formula continuation subsection run into the numbered moments proved by its source markers",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_INTRO_LIST_TAIL_MOMENT_SPLIT": {
      "description": "base statute source normalization split multi-moment tail prose after an intro-list moment into peer subsections",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_NUMBERING_REPAIR": {
      "description": "base statute source normalization repaired or explicitly witnessed a numbering anomaly in the legal source tree",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_NUM_IN_INTRO_MISMATCH": {
      "description": "base statute source normalization detected a number-like intro/body token that could not be safely recovered into the sibling sequence",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_NUM_IN_INTRO_RECOVERED": {
      "description": "base statute source normalization recovered a missing item number from intro/body text into a numbered child",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_SECTION_ITEM_SUBSECTION_FOLD": {
      "description": "base statute source normalization folded section-level item continuations misencoded as subsections into their list-bearing moment",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_SUSPICIOUS_SHAPE": {
      "description": "base statute source normalization detected a suspicious source shape and preserved it with an explicit witness",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_TABLE_CONTINUATION_HEADER_REPAIR": {
      "description": "base statute source normalization repaired a malformed table continuation header row after merging an interrupted moment",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_TABLE_CONTINUATION_SUBSECTION_MERGE": {
      "description": "base statute source normalization merged a table-bearing continuation subsection back into its interrupted first moment",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_TABLE_NOTE_SUBSECTION_FOLD": {
      "description": "base statute source normalization folded synthetic table-note subsection wrappers into the table-bearing moment",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_TAG_RECLASSIFY": {
      "description": "base statute source normalization reclassified a mis-tagged structural node into the frontend IR shape",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_TAIL_PROSE_ABSORB": {
      "description": "base statute source normalization absorbed a tail-prose peer into the preceding numbered item wrap-up",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_TREATY_PROTOCOL_MOMENT_SPLIT": {
      "description": "base statute source normalization split a treaty protocol paragraph with explicit second-moment anaphora into peer subsections",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_UNNUMBERED_PARAGRAPH_PEER": {
      "description": "base statute has unnumbered paragraph as peer of numbered paragraphs",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "base_source_analysis",
      "role": "observation"
    },
    "BASE_UNNUMBERED_PEER_REPARENT": {
      "description": "base statute source normalization reparented an unnumbered paragraph peer into the preceding numbered item",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "BASE_UNNUMBERED_SUBPARAGRAPH_MOMENT_SPLIT": {
      "description": "base statute source normalization split an unnumbered subparagraph payload out into a peer subsection moment",
      "enforcement": "info",
      "family": "recovery",
      "owner": "statute",
      "phase": "source_normalize",
      "role": "observation"
    },
    "CANONICAL_OP.OP_COVERAGE_GAP": {
      "description": "a candidate operation neither lowered to a canonical op nor residualized at the canonical-op lowering waist: the candidate-op coverage account is not a partition (owned + violation != total); detail carries the owned/violation/total counts witnessing the gap",
      "enforcement": "warn",
      "family": "violation",
      "owner": "compile_amendment",
      "phase": "build_canonical_op_stage",
      "role": "observation"
    },
    "COMMENCEMENT.OP_WITHOUT_TEMPORAL_AUTHORIZATION": {
      "description": "A LegalOperation reached timeline compilation without a matching commencement TemporalEvent and without a pending/unresolved/manual-frontier classification.",
      "enforcement": "strict_fail",
      "family": "audit",
      "owner": "commencement_totality_audit",
      "phase": "compile-timelines",
      "role": "observation"
    },
    "COMPARE.EID_DOUBLE_CLASSIFIED": {
      "description": "one EID classified into >=2 of {deterministic_gap, manual_compilation_frontier, oracle_suspect} for the same statute",
      "enforcement": "strict_fail",
      "family": "violation",
      "owner": "compare_oracle_classification",
      "phase": "compare_oracle_classification",
      "role": "observation"
    },
    "COMPARE.UNADJUDICATED_ORACLE_DIVERGENCE.RESOLVED_BY_ATTESTATION": {
      "description": "unadjudicated oracle divergence resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "COMPILE.VALUE_UNAVAILABLE": {
      "description": "PhaseResult.output is absent; the public dossier value is unavailable, not an empty successful bundle",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "compile_facade",
      "phase": "compile_facade",
      "role": "obligation"
    },
    "COVERAGE.BODY_UNIT_IGNORED": {
      "description": "body coverage ignored a malformed or unlabeled source unit and preserved an explicit witness",
      "enforcement": "warn",
      "family": "audit",
      "owner": "grafter_uncovered",
      "phase": "coverage_analysis",
      "role": "observation"
    },
    "COVERAGE.CLAIM_REJECTED": {
      "description": "body coverage rejected an unsupported or targetless coverage claim and preserved an explicit witness",
      "enforcement": "warn",
      "family": "audit",
      "owner": "grafter_uncovered",
      "phase": "coverage_analysis",
      "role": "observation"
    },
    "COVERAGE.CLAIM_UNMATCHED": {
      "description": "A coverage claim has no covered unit reference, or a referenced unit id matches neither the source-unit nor target-unit universe; the claim remains in the report and the unaccounted reference is surfaced as a typed residual.",
      "enforcement": "strict_fail",
      "family": "audit",
      "owner": "coverage_totality_audit",
      "phase": "coverage-totality",
      "role": "observation"
    },
    "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED": {
      "description": "chapter-level INSERT plan has high uncovered body ratio; fallback proceeded with degraded confidence",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "coverage_analysis",
      "role": "obligation"
    },
    "COVERAGE.PAYLOAD_REALIZATION_BLOCKED_BY_APPLY_FAILURE": {
      "description": "post-amendment realization audit classified missing payload text as derivative of a failed apply operation",
      "enforcement": "info",
      "family": "audit",
      "owner": "replay",
      "phase": "post_apply_payload_realization",
      "role": "observation"
    },
    "COVERAGE.PAYLOAD_REALIZATION_EXPIRED_SOURCE_WINDOW": {
      "description": "post-amendment realization audit classified missing materialized payload text as an applied temporary source window that expired before the query horizon",
      "enforcement": "info",
      "family": "audit",
      "owner": "replay",
      "phase": "post_apply_payload_realization",
      "role": "observation"
    },
    "COVERAGE.PAYLOAD_REALIZATION_GAP": {
      "description": "source amendment payload text was not realized in the immediate post-amendment folded state",
      "enforcement": "warn",
      "family": "audit",
      "owner": "replay",
      "phase": "post_apply_payload_realization",
      "role": "observation"
    },
    "COVERAGE.PAYLOAD_REALIZATION_SHADOWED_BY_SAME_AMENDMENT": {
      "description": "post-amendment realization audit suppressed an earlier payload because a later same-amendment replace superseded its target",
      "enforcement": "info",
      "family": "audit",
      "owner": "replay",
      "phase": "post_apply_payload_realization",
      "role": "observation"
    },
    "COVERAGE.PAYLOAD_REALIZATION_SUPERSEDED_BY_LATER_AMENDMENT": {
      "description": "post-amendment realization audit classified missing final-product payload text as superseded by a later applied amendment",
      "enforcement": "info",
      "family": "audit",
      "owner": "replay",
      "phase": "post_apply_payload_realization",
      "role": "observation"
    },
    "COVERAGE.UNIT_UNCLASSIFIED": {
      "description": "A source unit was neither claimed by an op (covered) nor classified as a typed gap by the coverage disposition: it fell out of the coverage partition with no owner (a silent drop).",
      "enforcement": "strict_fail",
      "family": "audit",
      "owner": "coverage_totality_audit",
      "phase": "coverage-totality",
      "role": "observation"
    },
    "COVERAGE.UNRESOLVED_BODY_GAP": {
      "description": "body coverage found an unresolved uncovered unit that could not be synthesized automatically",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "grafter_uncovered",
      "phase": "coverage_analysis",
      "role": "obligation"
    },
    "DEFINITION.DUPLICATE_DEFINITION": {
      "description": "a defined term is bound more than once per (PIT, scope); exactly one definition site per scope is the totality contract",
      "enforcement": "warn",
      "family": "ambiguity",
      "owner": "fi_surface_totality",
      "phase": "surface_totality",
      "role": "observation"
    },
    "DEFINITION.ORPHAN_DEFINITION_REFERENCE": {
      "description": "a reference to a defined term has no resolvable definition in scope (used before / without an in-scope definition site)",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "fi_surface_totality",
      "phase": "surface_totality",
      "role": "observation"
    },
    "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE": {
      "description": "sparse omission subsections aligned to live tree order",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.AMBIGUOUS_BINDING": {
      "description": "subsection slot has multiple equally-valid candidate bindings",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.CHAPTER_SEED_REPAIR": {
      "description": "missing chapter container was inserted from an amendment body before replay",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "chapter_seed",
      "phase": "execute_replay_plan",
      "role": "observation"
    },
    "ELAB.CHAPTER_SEED_SKIP": {
      "description": "ops targeting chapters already seeded from the same amendment body were suppressed",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY": {
      "description": "chapter-seed pre-scan could not inspect a source artifact needed to prove completeness",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "chapter_seed",
      "phase": "execute_replay_plan",
      "role": "obligation"
    },
    "ELAB.COLLAPSE_FLATTENED_FIRST_SUBSECTION_LIST": {
      "description": "flattened first-subsection list rows collapsed into owned paragraph/subparagraph payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.CONTAINER_PRUNED_SHADOWED": {
      "description": "sections pruned from container payload because they shadow live tree members",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.DROP_ITEM_REPLACES_MISSING": {
      "description": "item-replace ops dropped because their targets are absent from sparse payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.DROP_REDUNDANT_ITEM_OPS_IN_SPARSE_SLOT": {
      "description": "item INSERT ops dropped because a same-slot sparse payload already carries the item body",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.DUPLICATE_TABLE_NOTE_BLOCK_PRUNED": {
      "description": "adjacent duplicate note-row block pruned from an explicitly targeted table replacement payload",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.FLAT_DOTTED_BODY_PAYLOAD_SURFACE": {
      "description": "flat body rows were projected to the exact dotted descendants already proved by the source structural resolver",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.FOLD_MULTI_TARGET_SUBSECTION_LIST_WRAPUPS": {
      "description": "source-split wrap-up slots folded into explicitly replaced list-shaped subsection payloads",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.FOLD_SINGLE_INSERT_SUBSECTION_LIST_TAIL": {
      "description": "source-split sibling tail folded into the one explicitly inserted list-shaped subsection payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.HEADING_TAGGED_SUBSECTION_PAYLOAD": {
      "description": "body-bearing section heading admitted as an explicitly targeted subsection payload slot",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.HISTORICAL_TOP_LEVEL_ITEM_AS_SUBSECTION": {
      "description": "historical top-level kohta wording mapped to direct subsection targets when source payload and live tree prove parenthesized subsection siblings",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.INSERT_BEFORE_MOVED_SAME_TARGET_SLOT": {
      "description": "same-target sparse insert was bound to the slot before an explicitly moved replacement target",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.INTERNAL_ORDERED_LIST_INSERT_REWRITE": {
      "description": "internal ordered-list section update rewritten from an unsafe whole-section replace to item inserts",
      "enforcement": "info",
      "family": "audit",
      "owner": "payload_elaboration",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.LAW_LEVEL_TEXT_PATCH_SEPARATE_LANE": {
      "description": "law-level text patch bypassed structural AmendmentOp conversion because it executes through the law-level text patch lane",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.LEADING_OMISSION_ANCHOR_PREFIX_MERGE": {
      "description": "leading section omission preserved a live same-subsection prefix before an explicit payload anchor",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "merge",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.LEADING_SUBSECTION_HEADING_PAYLOAD": {
      "description": "whole-section payload leading subsection promoted to section heading and following subsection slots shifted",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.LOCAL_DENSE_SUBSECTION_NUMBERING": {
      "description": "locally dense sparse subsection numbering was rebound to explicit target moments",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.MISSING_PAYLOAD_SURFACE": {
      "description": "section_ir absent despite non-trivial ops; no payload surface to elaborate",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.MIXED_SPARSE_SLOT_CROSS_PARAGRAPH": {
      "description": "sparse slot contains both item-level and plain ops targeting different paragraphs",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.NAMED_ROW_COMPOUND_EXPRESSION_BRIDGE": {
      "description": "paired-expression compound payload row supplied a uniquely witnessed live tail for a named sibling repeal",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.NAMED_ROW_EXPRESSION_PAIR_BRIDGE": {
      "description": "paired-expression structural row evidence supplied a unique payload-language alias for a named row target",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_group_elaboration",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.NAMED_ROW_PROVINCE_TABLE_MERGE": {
      "description": "partial province-table payload merged into live table using named_row_targets",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.NORMALIZE_ITEM_LIKE_TARGET": {
      "description": "item-like target normalized from guessed provenance into a concrete live slot",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.NUMBERED_TABLE_CHILD_GROUP_SPLIT": {
      "description": "numbered-table proxy compiled separately from explicit child targets to preserve mutation authority",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_amendment",
      "phase": "compile_amendment_ops",
      "role": "observation"
    },
    "ELAB.NUMBERED_TABLE_COMPANION_SUBSECTION_BINDING": {
      "description": "single non-table companion subsection bound to an explicit numbered-table moment target after sparse omission alignment",
      "enforcement": "info",
      "family": "audit",
      "owner": "payload_elaboration",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.NUMBERED_TABLE_TARGET_MERGE": {
      "description": "explicit numbered-table target merged into live section without authorizing a whole-section replacement",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.NUMBERED_TABLE_XML_SUBSECTION_OFFSET": {
      "description": "legal moment target rebound to the following XML subsection because a numbered table occupies a source subsection slot",
      "enforcement": "info",
      "family": "audit",
      "owner": "payload_elaboration",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.OMISSION_EXPANSION": {
      "description": "omission expansion was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "apply",
      "role": "obligation"
    },
    "ELAB.PAIRED_EXPRESSION_EXPLICIT_SUBSECTION_BOUNDARIES": {
      "description": "paired payload kept its explicit subsection boundaries because typed item witnesses crossed local payload numbering",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION": {
      "description": "paired expression body text was projected onto the operation-language structural template after an exact shape proof",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED": {
      "description": "the bound replay profile requires the paired-expression structural projection before legal-state lowering",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_group",
      "phase": "_build_group_surface",
      "role": "obligation"
    },
    "ELAB.PAIRED_EXPRESSION_SPARSE_RECOVERY": {
      "description": "paired expression sparse payload recovery was admitted only after exact single-candidate slot and source-positional proofs",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.PAYLOAD_COMPLETENESS": {
      "description": "payload completeness witness emitted before apply to classify tail policy and completeness confidence",
      "enforcement": "warn",
      "family": "audit",
      "owner": "payload_normalize",
      "phase": "_elaborate_group",
      "role": "observation"
    },
    "ELAB.POSITIONAL_FALLBACK_BINDING": {
      "description": "subsection slot label did not match the target; payload was bound by positional order",
      "enforcement": "warn",
      "family": "ambiguity",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.POSITIONAL_FALLBACK_ORDER_MISMATCH": {
      "description": "positional-fallback payload slots disagree with declared target moment order (candidate mis-bind)",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT": {
      "description": "source-adjacent preceding cross-heading was classified as carried context because no typed heading-placement operation claimed it",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.PRUNE_CARRIED_SUBSECTIONS_OUTSIDE_TARGET_MOMENT": {
      "description": "carried sibling subsections were pruned from a section payload that only owns one targeted moment",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE": {
      "description": "duplicate-target sparse replace was rebound from the shared visible target to the shifted successor slot",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.REBASE_ITEM_TARGET_TO_SPARSE_SLOT_LABEL": {
      "description": "item-like target rebound from a guessed label to the sparse slot label selected by payload normalization",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.REBASE_REPLACED_RENUMBER_SOURCE": {
      "description": "same-wave replacement of a renumbered subsection source was rebound onto the typed destination",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.REBASE_SPARSE_STALE_PREDECESSOR": {
      "description": "sparse subsection replace was rebound from the nominal target to the predecessor based on live-text similarity",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.RECODIFICATION_DESTINATION_PAYLOAD_SURFACE": {
      "description": "same-group recodification payload selected from destination section when source-number body is absent or an omission shell",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.REGISTRY_PIPELINE": {
      "description": "named elaboration pipeline executed under registry rule ids",
      "enforcement": "info",
      "family": "audit",
      "owner": "audit",
      "phase": "recover_uncovered_body_ops",
      "role": "observation"
    },
    "ELAB.REGISTRY_STAGE": {
      "description": "one registry-owned elaboration stage executed",
      "enforcement": "info",
      "family": "audit",
      "owner": "audit",
      "phase": "run_registered_elaboration_stage",
      "role": "observation"
    },
    "ELAB.REJECTED_OPERATION": {
      "description": "operation was rejected before apply during frontend fallback gating, elaboration, or constraint filtering",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_elaborate_group",
      "role": "observation"
    },
    "ELAB.RENUMBER_DESTINATION_PAYLOAD_SLOT": {
      "description": "subsection renumber destination was bound to an explicit carried payload slot",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.RENUMBER_DESTINATION_PAYLOAD_SURFACE": {
      "description": "pure renumber payload selected from destination section rather than source label",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.RENUMBER_SOURCE_LABEL_PAYLOAD_NOT_CLAIMED": {
      "description": "pure renumber left same-label source-body payload unclaimed because relabel payload belongs at destination label",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.RESTORE_HEADING_FOR_EXPLICIT_FACET": {
      "description": "typed source heading restored to a sparse prepared payload for an explicit same-section heading facet op",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_group_elaboration",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SAME_TARGET_ITEM_SLOT_SHARING": {
      "description": "item operations with the same subsection target shared an already-owned sparse payload slot",
      "enforcement": "info",
      "family": "audit",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.SOURCE_PATHOLOGY": {
      "description": "source XML structural anomaly detected during elaboration or replay",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "grafter",
      "phase": "_elaborate_group",
      "role": "observation"
    },
    "ELAB.SPARSE_DESCENDANT_LABEL_OMISSION_MERGE": {
      "description": "sparse omission payload row replaced a uniquely labelled live descendant while preserving live subsection shape",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "merge",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPARSE_OMISSION_TAIL_CLAIM": {
      "description": "explicit descendant target claimed the unique post-omission subsection payload carried by another source section",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.SPARSE_OMISSION_TAIL_PRUNED_FROM_CARRIER": {
      "description": "post-omission subsection payload pruned from its carrier section after an explicit descendant target claimed it",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPARSE_PARTIAL_SCOPE_ROW_OMISSION_REPEAL": {
      "description": "sparse osalta amendment lowered from source modify verb to explicit named paragraph-row repeal",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "ELAB.SPARSE_PAYLOAD_LEFTOVER": {
      "description": "unassigned payload slots remain after elaboration; non-blocking",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_elaborate_group",
      "role": "obligation"
    },
    "ELAB.SPARSE_PLAIN_SUBSECTION_SHELL_CONTINUATION_MERGE": {
      "description": "colon-ending sparse subsection shell merged into the previous authorized intro while its immediate continuation slot was rebound to the already-authorized plain subsection replacement",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_elaboration",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.SPARSE_SLOT_BINDING": {
      "description": "subsection slot bound to a payload position (diagnostic trace)",
      "enforcement": "info",
      "family": "audit",
      "owner": "grafter",
      "phase": "_elaborate_group",
      "role": "observation"
    },
    "ELAB.SPLIT_FINAL_LIST_ITEM_TRAILING_SUBSECTION": {
      "description": "detached sentence glued to the final list item promoted to a following subsection",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPLIT_FLATTENED_INSERT_SUBSECTION_TAIL": {
      "description": "flattened insert-subsection tail split to explicit consecutive source targets",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPLIT_FUSED_RESTARTED_CONSECUTIVE": {
      "description": "fused restarted subsection split across consecutive replace ops",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPLIT_MIXED_SPARSE_SLOT_CROSS_PARAGRAPH_PAYLOAD": {
      "description": "plain moment payload was pruned so cross-paragraph item bodies remain owned by their explicit item ops",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.SPLIT_SINGLE_TARGET_SUBSECTION_CARRIED_LIVE_TAIL": {
      "description": "carried live sibling text trimmed from the explicitly targeted sparse subsection payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPLIT_SPARSE_OMISSION_CONSECUTIVE": {
      "description": "single sparse-omission subsection split across consecutive replace ops",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.SPLIT_TARGET_SUBSECTION_INTRO_LIST_TAIL": {
      "description": "source-split target subsection prefix and intro/list tail folded into one owned payload slot",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.STRICT_REJECTED_OPERATION": {
      "description": "operation was rejected before apply during frontend fallback gating, elaboration, or constraint filtering",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_elaborate_group",
      "role": "obligation"
    },
    "ELAB.STRICT_REJECTED_SOURCE_PATHOLOGY": {
      "description": "strict profile rejected a suspicious non-literal source path",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "grafter",
      "phase": "_elaborate_group",
      "role": "obligation"
    },
    "ELAB.TARGETED_INNER_OMISSION_RESOLUTION": {
      "description": "targeted section merge resolved a direct subsection omission against its exact live slot",
      "enforcement": "info",
      "family": "audit",
      "owner": "merge",
      "phase": "merge_section_with_invariants",
      "role": "observation"
    },
    "ELAB.TARGET_AMBIGUITY_UNCLASSIFIED.RESOLVED_BY_ATTESTATION": {
      "description": "unclassified target ambiguity resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.TARGET_SELECTION_REQUIRED.RESOLVED_BY_ATTESTATION": {
      "description": "target selection requirement resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.TARGET_VERSION_SELECTOR_CHAIN_LATEST": {
      "description": "one source-ordered cited-act chain selected its last citation as the target version",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.TARGET_VERSION_SELECTOR_DESCENDANT_PROVENANCE_ONLY": {
      "description": "mixed-language cited-version evidence retained as provenance for an exact source-owned descendant without authorizing a target-version dependency",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.TARGET_VERSION_SELECTOR_HEADING_PROVENANCE_ONLY": {
      "description": "mixed-language cited-version evidence retained as provenance for an exact source-owned heading without authorizing a target-version dependency",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED": {
      "description": "source expression language selected exactly one fully accounted cited-version candidate for an exact whole-section replacement",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.TARGET_VERSION_SELECTOR_RECOVERY_DEFERRED": {
      "description": "unique generic cited-version evidence deferred from a typed mixed-explicit candidate to uncovered-body recovery",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "ELAB.TARGET_VERSION_SELECTOR_RECOVERY_REBOUND": {
      "description": "unique parser-validated cited-version evidence rebound to a canonical operation minted by uncovered-body recovery",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uncovered_body_recovery",
      "phase": "uncovered_body_recovery",
      "role": "observation"
    },
    "ELAB.TEXT_TABLE_ROW_CONTINUATION": {
      "description": "textual table-row sibling subsections folded into the explicitly targeted subsection payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.TRAILING_SPARSE_INSERT_BINDING": {
      "description": "a lone trailing sparse INSERT was bound to the last remaining payload slot",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.TYPED_DESCENDANT_PAYLOAD_PROJECTION": {
      "description": "section payload projected to the uniquely matching typed descendant item slots before source normalization",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_group_surface",
      "phase": "_build_group_surface",
      "role": "observation"
    },
    "ELAB.UNASSIGNED_SPARSE_SLOTS": {
      "description": "payload slots remain unassigned after subsection elaboration",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.UNCLASSIFIED_MODAL_SURFACE.RESOLVED_BY_ATTESTATION": {
      "description": "unclassified modal surface resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.UNLABELED_ADJACENT_SECTION_CONTINUATION": {
      "description": "unlabeled adjacent amendment section was admitted as continuation of the selected numbered section payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "amendment_payload_lookup",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "ELAB.UNLABELED_TABLE_ITEM_ROW_SOURCE_ORDER": {
      "description": "same-moment item operations were bound to unlabeled table-row payloads in source order",
      "enforcement": "info",
      "family": "audit",
      "owner": "payload_normalize",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "ELAB.UNLOCATED_SOURCE_LABELED_PURPOSE.RESOLVED_BY_ATTESTATION": {
      "description": "unlocated source-labeled purpose resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.UNRESOLVED_COMMITTEE_REPORT_REFERENCE.RESOLVED_BY_ATTESTATION": {
      "description": "unresolved committee report reference resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.UNRESOLVED_EU_ACT_REFERENCE.RESOLVED_BY_ATTESTATION": {
      "description": "unresolved EU act reference resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.UNRESOLVED_INLINE_STATUTE_CITATION.RESOLVED_BY_ATTESTATION": {
      "description": "unresolved inline statute citation resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.UNRESOLVED_POOL_ADDRESS.RESOLVED_BY_ATTESTATION": {
      "description": "unresolved pool address resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "ELAB.WRAPPER_ORPHAN_SUBSECTION_CONTINUATION": {
      "description": "wrapper-level orphan amendment subsections were admitted as continuation of the selected numbered section payload",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "amendment_payload_lookup",
      "phase": "group_payload_normalization",
      "role": "observation"
    },
    "EVID.ASSERTION_RETRACTED_AFTER_CONSUMPTION": {
      "description": "assertion was retracted after it was consumed by a build",
      "enforcement": "warn",
      "family": "audit",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "observation"
    },
    "EVID.ATTESTATION_POLICY_FAILED": {
      "description": "evidence policy predicate not satisfied for assertion",
      "enforcement": "warn",
      "family": "audit",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "observation"
    },
    "EVID.ATTESTATION_POLICY_SATISFIED": {
      "description": "evidence policy predicate satisfied for assertion",
      "enforcement": "info",
      "family": "audit",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "observation"
    },
    "EVID.DIAGNOSTIC_NOT_SELF_EVIDENCING": {
      "description": "a source-text-failure residual embeds no verbatim offending snippet (empty text field): an opaque diagnostic, not self-evidencing",
      "enforcement": "warn",
      "family": "audit",
      "owner": "diagnostic_self_evidencing",
      "phase": "evidence_kernel",
      "role": "observation"
    },
    "EVID.FI_AMENDMENT_VERTICAL_CANONICAL_STAGE_UNAVAILABLE": {
      "description": "canonical-stage observation is unavailable under the unit-owned amendment vertical; normalize/compile member-meaning producers stay poisoned",
      "enforcement": "warn",
      "family": "audit",
      "owner": "amendment_vertical_unavailable",
      "phase": "amendment_vertical_observation",
      "role": "observation"
    },
    "EVID.FI_AMENDMENT_VERTICAL_COMPILE_DERIVED_SIGNAL_PROFILE_ABSENT": {
      "description": "compile-derived commencement and lifecycle signals are profile-absent under the unit-owned amendment vertical; empty compile PhaseResult is not observed product",
      "enforcement": "warn",
      "family": "audit",
      "owner": "amendment_vertical_unavailable",
      "phase": "amendment_vertical_observation",
      "role": "observation"
    },
    "EVID.FI_AMENDMENT_VERTICAL_MAINTAINED_BINDING_MISSING": {
      "description": "maintained selected-family requirement applies but the complete FinlandSelectedFamilyProcessHandoffBundle is absent (missing handoff or bare staged admission); caller disclosure and optional formula custody do not waive; predecessor member meaning stays withheld",
      "enforcement": "strict_fail",
      "family": "audit",
      "owner": "amendment_vertical_unavailable",
      "phase": "amendment_vertical_observation",
      "role": "obligation"
    },
    "EVID.FI_AMENDMENT_VERTICAL_OUTSIDE_SELECTED_FAMILY_COMPATIBILITY": {
      "description": "requirement membership is outside the bounded maintained selected-family claim; retained compatibility disposition is returned with non-authorizing caller disclosure footing",
      "enforcement": "info",
      "family": "audit",
      "owner": "amendment_vertical_unavailable",
      "phase": "amendment_vertical_observation",
      "role": "observation"
    },
    "EVID.FI_SOURCE_GROUP_BINDING_QUALIFIED": {
      "description": "typed FI source group uniquely and totally bound to the exact canonical producer-stage members without execution authority",
      "enforcement": "info",
      "family": "audit",
      "owner": "source_group_binding",
      "phase": "source_to_canonical_binding",
      "role": "observation"
    },
    "EVID.FI_SOURCE_GROUP_BINDING_UNQUALIFIED": {
      "description": "FI source-to-canonical group evidence could not be uniquely and totally qualified; ordinary replay remains unchanged",
      "enforcement": "warn",
      "family": "audit",
      "owner": "source_group_binding",
      "phase": "source_to_canonical_binding",
      "role": "observation"
    },
    "EVID.NEGATIVE_EVIDENCE_BOUND_REACHED": {
      "description": "bounded negative-evidence search completed without finding a counterexample",
      "enforcement": "info",
      "family": "audit",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "observation"
    },
    "EVID.OBSERVATION_PROMOTED_TO_AUTHORITY": {
      "description": "apply-path authority source set contained a finding whose registry role is 'observation', breaching the §2.10 evidence->authority firewall",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "execution_authorization",
      "phase": "apply_authority_audit",
      "role": "violation"
    },
    "EVID.PURPOSE_INDEX_REQUIRED": {
      "description": "purpose index is required by the active build profile",
      "enforcement": "warn",
      "family": "audit",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "observation"
    },
    "EVID.REPLAY_AUTHORIZATION_PROOF_OBSERVED": {
      "description": "a state-mutating op landed through the universal apply seam with no resolvable ExecutionAuthorization (rule_id + required proofs); surfaced as a non-blocking observation in the seam observe lane (the firewall-hole witness), never promoted to authority",
      "enforcement": "warn",
      "family": "audit",
      "owner": "apply_seam",
      "phase": "apply",
      "role": "observation"
    },
    "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED": {
      "description": "a state-mutating op landed without resolving an ExecutionAuthorization (rule_id + required proofs) under strict mode",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_resolved_op",
      "phase": "apply",
      "role": "violation"
    },
    "EVID.RESIDUAL_LEDGER_NONMONOTONE": {
      "description": "a residual counted in a stage's coverage violation class is absent from that stage's committed residual ledger (or vice versa): a non-monotone per-stage residual account (no silent loss)",
      "enforcement": "warn",
      "family": "audit",
      "owner": "stage_residual_monotonicity",
      "phase": "certificate_dossier",
      "role": "observation"
    },
    "EVID.SOURCE_LOCATOR_DIGEST_CONFLICT": {
      "description": "one source locator carries two distinct content digests across observations: an in-place byte mutation of an external witness (source plane must be append-only — a re-publish is a new manifestation, never a silent overwrite behind the same locator)",
      "enforcement": "warn",
      "family": "external_drift",
      "owner": "source_witness",
      "phase": "know_invariants",
      "role": "observation"
    },
    "EVID.SOURCE_WITNESS_UNCHECKABLE_MISSING_DIGEST": {
      "description": "a source record names an artifact with no resolvable content digest (referenced-only/lost/digest-unknown): UNCHECKABLE for source-monotonicity, never INVALID (absent bytes => cannot check, not a violation)",
      "enforcement": "info",
      "family": "audit",
      "owner": "source_witness",
      "phase": "know_invariants",
      "role": "observation"
    },
    "EVID.UNKNOWN_ATTESTATION_POLICY": {
      "description": "an ExecutionAuthorization reaching apply cites an evidence policy id not present in the known/pinned policy set (attestation-policy gap)",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "violation"
    },
    "FI.ATTACHMENT_IR_STORE_ABSENT": {
      "description": "the checked attachment IR store was absent under the data root; attachment supplements were parsed live from the PDF bytes",
      "enforcement": "warn",
      "family": "projection_drift",
      "owner": "attachment_ir",
      "phase": "prepare_replay_plan",
      "role": "observation"
    },
    "FI.COMMENCEMENT_PROVISION_OPERATIVE_CLAUSE_UNACCOUNTED": {
      "description": "a governed voimaantulosäännös repeal clause produced no lowerable target and was not dropped silently",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "vts",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "FI.COMMENCEMENT_PROVISION_PARAGRAPHIZED_REPEAL_FRAGMENT_UNPARSED": {
      "description": "paragraphized voimaantulosäännös source mentioned the parent statute but no single paragraph yielded a lowerable repeal fragment",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "vts",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "FI.COMMENCEMENT_PROVISION_SAVING_EXCEPTION_UNPARSED": {
      "description": "a voimaantulosäännös repeal sentence carries a saving or exception qualifier no production parsed; its targets were not repealed",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "vts",
      "phase": "frontend_extraction",
      "role": "obligation"
    },
    "FI.COMMENCEMENT_PROVISION_SKIPPED_TARGET_UNSUPPORTED": {
      "description": "voimaantulosäännös target was parsed but skipped because no safe typed repeal carrier exists",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "vts",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "FI.COMMENCEMENT_PROVISION_SOURCE_UNREADABLE_OR_EMPTY": {
      "description": "voimaantulosäännös pre-scan could not inspect source XML or found no inspectable source containers",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "vts",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "FI.COMMENCEMENT_PROVISION_WHOLE_LAW_COMPLEMENT_UNRESOLVED": {
      "description": "a whole-law repeal with excluded units stayed unresolved instead of repealing the excluded units",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "vts",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "FI.DOTTED_SUBPROVISION_SOURCE_PROOF": {
      "description": "a Finnish dotted sub-provision target was proved by one unique source-IR structure",
      "enforcement": "info",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "FI.DOTTED_SUBPROVISION_SOURCE_PROOF_BLOCKED": {
      "description": "a Finnish dotted sub-provision target stayed residual because source structure was missing, ambiguous, or unsupported",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "obligation"
    },
    "FI.PREAMBLE_BODY_POST_ROUTING_FALLBACK": {
      "description": "section 1 body text replaced the parsed preamble (fi: johtolause) after routing",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "FI.PREAMBLE_BODY_PRE_ROUTING_FALLBACK": {
      "description": "section 1 body text replaced the parsed preamble (fi: johtolause) before routing",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND": {
      "description": "original-operation capture refused: SourceExpressionDenominatorAccount source_hash is not bound to exact parser input",
      "enforcement": "strict_fail",
      "family": "violation",
      "owner": "_capture_legal_operation_product",
      "phase": "frontend_compile",
      "role": "obligation"
    },
    "FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED": {
      "description": "sparse emission custody remained unresolved and must block strict qualification/reporting",
      "enforcement": "strict_fail",
      "family": "audit",
      "owner": "sparse_emission_projection",
      "phase": "sparse_subsection_elaboration",
      "role": "obligation"
    },
    "FI_SPARSE_SOURCE_LO_TRANSPORT_ACCOUNTED": {
      "description": "source-owned sparse assignment was transported to the source legal operation before lowering",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_group_lowering",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "FI_SUBSECTION_REPLACE_CONTEXT_ACCOUNTED": {
      "description": "carried live subsections in a sparse REPLACE were independently accounted",
      "enforcement": "info",
      "family": "audit",
      "owner": "subsection_context_account",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "FI_SUBSECTION_REPLACE_CONTEXT_UNRESOLVED": {
      "description": "carried-context account for a sparse REPLACE remains unresolved",
      "enforcement": "info",
      "family": "audit",
      "owner": "subsection_context_account",
      "phase": "sparse_subsection_elaboration",
      "role": "observation"
    },
    "FW.SURFACE_NODE_REPLAY_AUTHORITY_UNWITNESSED": {
      "description": "whole-tree closure: a surface-origin node in the materialized replay tree minted replay authority with no typed ExecutionAuthorization promotion",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_tree_closure",
      "phase": "apply",
      "role": "violation"
    },
    "LABEL_EID_DIVERGENCE": {
      "description": "base statute has paragraph with label/eId numeric mismatch",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "statute",
      "phase": "base_source_analysis",
      "role": "observation"
    },
    "LINEAGE.BRANCH_AMBIGUITY": {
      "description": "one exact lineage source has multiple active successors; the ambiguous branch is retained as a finding and no successor is selected",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "timeline_lineage",
      "phase": "lineage_ledger_build",
      "role": "violation"
    },
    "LINEAGE.CYCLE": {
      "description": "migration/lineage segments form a cycle (an eId migrates into its own ancestry); non-terminating materialization / repeated-PIT hash drift; detail.cycle carries the address witness",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "timeline_lineage",
      "phase": "lineage_ledger_build",
      "role": "violation"
    },
    "LINEAGE.UNCLASSIFIED_PROVISION_MIGRATION.RESOLVED_BY_ATTESTATION": {
      "description": "unclassified provision migration resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "LOWER.BODY_CHAPTER_DECLARED_MOVE_REPLACE": {
      "description": "section REPLACE target was retargeted to the chapter destination declared by an explicit move rider",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.BODY_CHAPTER_DESCENDANT_SCOPE_CORRECTION": {
      "description": "descendant section REPLACE target chapter was corrected from amendment-body chapter placement",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.BODY_CHAPTER_INSERT_SCOPE_CORRECTION": {
      "description": "section INSERT target chapter was corrected from amendment-body chapter placement",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.BODY_CHAPTER_INSERT_SCOPE_WITHHELD_STEM_OWNER": {
      "description": "raw amendment-body chapter placement was not allowed to override a suffix section scope corroborated by the typed same-amendment stem operation",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE": {
      "description": "section REPLACE was lowered to INSERT+MOVE because the source body moved it under a new letter-suffix chapter",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.CARRY_FORWARD_LIVE_SECTION_RETARGET": {
      "description": "scoped section target was rebound to a body-backed unique live section path",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.CLAUSE_AST_NODE_UNSUPPORTED_GENERIC_LOWERING": {
      "description": "clause AST node has no generic LegalOperation lowering at the ingress seam",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "extract_legal_ops_from_parse_result",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "LOWER.CONTEXT_DEPENDENT_ANCHOR": {
      "description": "op target depends on chapter/part scope carry-forward for address resolution",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_observations",
      "phase": "frontend_scope",
      "role": "observation"
    },
    "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION": {
      "description": "context-dependent anchor resolution was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "lower",
      "role": "obligation"
    },
    "LOWER.EXPLICIT_CHUNK_SCOPE": {
      "description": "op target scope was carried from an explicit source chunk in the preamble",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_observations",
      "phase": "frontend_scope",
      "role": "observation"
    },
    "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED": {
      "description": "explicit source chunk scope was required to resolve the target address",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "lower",
      "role": "obligation"
    },
    "LOWER.EXPLICIT_SCOPE_REWRITE": {
      "description": "explicit scope from source was rewritten using live-tree uniqueness or fallback heuristics",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_observations",
      "phase": "frontend_scope",
      "role": "observation"
    },
    "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED": {
      "description": "explicit source scope was rewritten using live-tree fallback or uniqueness heuristics",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "lower",
      "role": "obligation"
    },
    "LOWER.ITEM_AS_SUBSECTION_TARGET_REWRITE": {
      "description": "definition-section kohta target was rewritten to a subsection target when source and live structure encode the entry as a flat subsection",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "_compile_group",
      "role": "observation"
    },
    "LOWER.SAME_DESTINATION_MOVE_REPLACE_RIDER": {
      "description": "a typed explicit section target already represents the destination of its source-declared move+replace rider",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_observations",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "LOWER.SCOPE_CARRY_FORWARD": {
      "description": "op target requires chapter-scope carry-forward",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_observations",
      "phase": "frontend_scope",
      "role": "observation"
    },
    "LOWER.SURFACE_NODE_UNLOWERABLE_TO_PARSED_OP": {
      "description": "surface node kind has no ParsedOp representation in the legacy lowering bridge",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "lower_surface_clause_to_parsed_ops",
      "phase": "lower_surface",
      "role": "observation"
    },
    "LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP": {
      "description": "action-family conversion totality: a landed op's resolved action family differs from its parsed action with no named conversion witness",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "apply_op_closure_sweeps",
      "phase": "apply",
      "role": "observation"
    },
    "OVERLAY.EFFECT_EXECUTION_AUTHORIZATION_WITHOUT_PROMOTION": {
      "description": "whole-tree closure: an overlay-origin node is replay-authorized with no typed promotion event + witness",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_tree_closure",
      "phase": "apply",
      "role": "violation"
    },
    "OVERLAY.PROMOTION_WITNESS_INCOMPLETE": {
      "description": "whole-tree closure: an overlay-origin promotion does not cite provider_id+model_version OR registry_version+entry_id",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "apply_tree_closure",
      "phase": "apply",
      "role": "violation"
    },
    "OVERLAY.UNAUTHORIZED_PROMOTION": {
      "description": "an overlay-tagged IRNode carries effect_execution_authorization=True but has no typed ExecutionAuthorization promotion event with rule_id and witness (AGENTS.md §2.10)",
      "enforcement": "strict_fail",
      "family": "violation",
      "owner": "overlay_default_effect_execution_authorization_false_audit",
      "phase": "compile-timelines",
      "role": "obligation"
    },
    "PARSE.BODY_SECTION_REPLACE_FROM_ACT_WIDE_FORMULA": {
      "description": "an act-wide change formula supplied provision targets through labelled body sections",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "PARSE.COMMENCEMENT_SHAPE_NO_EFFECT": {
      "description": "a commencement/expiry meta clause was recognized but lowered to no executable effect intent",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "unsupported_meta_clause",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "PARSE.DUPLICATE_TARGET_OP": {
      "description": "two or more ops address the same extracted target",
      "enforcement": "warn",
      "family": "ambiguity",
      "owner": "frontend_observations",
      "phase": "frontend_ops",
      "role": "observation"
    },
    "PARSE.EXTRACTION_EMPTY": {
      "description": "all frontend extraction paths produced no operations",
      "enforcement": "warn",
      "family": "audit",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "PARSE.EXTRACTION_FALLBACK": {
      "description": "extraction fallback or heuristic parse was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "parse",
      "role": "obligation"
    },
    "PARSE.FALLBACK_OP_FROM_RAW_TEXT": {
      "description": "an executable op was minted from raw johtolause by a heuristic fallback recognizer (no typed parser owned the clause)",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "fallback",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "PARSE.FRONTEND_BLOCKING_DIAGNOSTIC": {
      "description": "frontend phase diagnostic blocks promotion until resolved",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "frontend_phase_surface",
      "phase": "frontend_phase_surface",
      "role": "obligation"
    },
    "PARSE.FRONTEND_DIAGNOSTIC": {
      "description": "frontend phase diagnostic projected into the governed finding ledger",
      "enforcement": "info",
      "family": "audit",
      "owner": "frontend_phase_surface",
      "phase": "frontend_phase_surface",
      "role": "observation"
    },
    "PARSE.FRONTEND_INTERNAL_ERROR": {
      "description": "frontend phase diagnostic reports an internal compiler error",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "frontend_phase_surface",
      "phase": "frontend_phase_surface",
      "role": "violation"
    },
    "PARSE.FUTURE_REPEAL_PRESCAN_DIAGNOSTIC": {
      "description": "future-repeal pre-scan could not inspect an amendment source or one best-effort extractor failed",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "future_repeal_prescan",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "PARSE.GRAMMAR_SKIP_PREAMBLE_REPEAL_LIST": {
      "description": "PEG extraction was intentionally skipped for a sec1 repeal-list fallback pattern",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "PARSE.META_CLAUSE_UNSUPPORTED": {
      "description": "meta clause was parsed but has no executable temporal/effect carrier in this frontend",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "effect_lowering",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "PARSE.PREAMBLE_CLAUSE_FAILED.RESOLVED_BY_ATTESTATION": {
      "description": "preamble clause parse failure resolved via provenance attestation",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "evidence_kernel",
      "phase": "evidence_kernel",
      "role": "barrier"
    },
    "PARSE.PROVISION_SCOPED_EXPIRY_UNLOWERED": {
      "description": "a validity end names a provision and cannot be lowered as a whole-amendment expiry",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "unsupported_meta_clause",
      "phase": "frontend_extraction",
      "role": "obligation"
    },
    "PARSE.PURE_REPEAL_CLAUSE_RECONSTRUCTED": {
      "description": "a repeal op was reconstructed from a raw repeal preamble clause because the typed pipeline produced no op for the target",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "repeal_clause",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "PARSE.REPEAL_RECYCLE_GUARD": {
      "description": "kumotaan repeal candidate was excluded because the same source also replaces that target",
      "enforcement": "info",
      "family": "audit",
      "owner": "repeal",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER": {
      "description": "move/renumber clause collapsed to plain duplicate REPLACE ops",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_observations",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "PARSE.STRICT_REJECTED_TARGET_GUESSING": {
      "description": "parse_ops fallback heuristic rejected by strict profile",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "obligation"
    },
    "PARSE.TARGET_GUESSING": {
      "description": "target guessing heuristic was needed",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "compile_result",
      "phase": "parse",
      "role": "obligation"
    },
    "PARSE.TARGET_STATE_COMMENCEMENT_EXCLUDED": {
      "description": "a typed commencement clause governs a target provision or instrument rather than the amending act",
      "enforcement": "info",
      "family": "audit",
      "owner": "effect_lowering",
      "phase": "frontend_extraction",
      "role": "observation"
    },
    "PARSE.UNOWNED_BODY_SECTION": {
      "description": "an enacting-formula body fallback accepted some body sections while leaving sibling body sections unowned",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "PROJECTION.REDERIVATION_DRIFT": {
      "description": "A committed projection row's projection_hash does not recompute from its own committed projection_payload under the dossier's pinned hash-view rule (opaque/hand-edited/stale-cache lineage).",
      "enforcement": "strict_fail",
      "family": "projection_drift",
      "owner": "projection_rederivation_audit",
      "phase": "projection-rederivation",
      "role": "observation"
    },
    "PROVENANCE.SOURCE_ANCHOR_MISSING": {
      "description": "An emitted LegalOperation carries no typed source anchor and no textual provenance footing (source_anchor / op raw_text / source raw_text / source statute_id all empty): a provenance-orphaned op that traces back to no source instruction.",
      "enforcement": "strict_fail",
      "family": "audit",
      "owner": "provenance_totality_audit",
      "phase": "provenance-totality",
      "role": "observation"
    },
    "REFERENCE.UNCLASSIFIED_REFERENCE": {
      "description": "an emitted ReferenceMention carries a cite_confidence outside the closed classification set (resolved/statute_only/ambiguous/open/broken/unsupported); the closed set was silently widened",
      "enforcement": "warn",
      "family": "violation",
      "owner": "fi_surface_totality",
      "phase": "surface_totality",
      "role": "observation"
    },
    "REPLAY.CITED_VERSION_SNAPSHOT_DROP": {
      "description": "a later amending act's stale item-scoped cited-version ancestor snapshot op was dropped from the materialized-state op stream because the cited act's same-effective snapshot structurally covers it; recorded as a witness so the legal-state op drop is never a silent omission",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "replay_products",
      "role": "observation"
    },
    "REPLAY.EDITORIAL_REPEAL_NOTICE_SUBSTRING": {
      "description": "replay-fold placeholder restoration recognised an existing editorial repeal notice by a residual 'kumottu' substring scan (no typed marker owns this case yet); recorded as a witness rather than a silent surface predicate",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "replay_products",
      "role": "observation"
    },
    "REPLAY.FOLD_TIMELINE_AUTHORITY_RESIDUAL": {
      "description": "replay fold and source-authorized timelines disagree; fold state was retained only as evidence and did not mint PIT authority",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "grafter",
      "phase": "replay_products",
      "role": "obligation"
    },
    "REPLAY.MATERIALIZED_ATTACHMENTS_WRAPPER_SPLIT": {
      "description": "materialized PIT product split fold-owned operative sections out of an attachments wrapper",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "replay_products",
      "role": "observation"
    },
    "REPLAY.MATERIALIZED_PROVISIONS_WRAPPER_PROJECTED": {
      "description": "materialized PIT product projected fold-owned provisions-wrapper children into legal topology",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "grafter",
      "phase": "replay_products",
      "role": "observation"
    },
    "REPLAY.NONDETERMINISM": {
      "description": "Replay is not a pure function of its inputs: materializing the same (base_state, ops, pit) twice produced a divergent output / content hash, indicating hidden-state leakage into the replay result.",
      "enforcement": "strict_fail",
      "family": "violation",
      "owner": "replay_determinism_audit",
      "phase": "replay-determinism",
      "role": "observation"
    },
    "REPLAY.TRANSITION_DETECTOR": {
      "description": "transition detector flagged sparse broad snapshot or shadow conflict",
      "enforcement": "warn",
      "family": "audit",
      "owner": "audit",
      "phase": "project_transition_detector_findings",
      "role": "observation"
    },
    "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET": {
      "description": "applied replay op touched paths outside its declared target",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply",
      "role": "violation"
    },
    "REPLAY_APPLY_BOUNDARY_UNRESOLVED": {
      "description": "applied replay op mutated the tree without a resolved target boundary",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply",
      "role": "violation"
    },
    "REPLAY_FAILED_OP_MUTATED_TREE": {
      "description": "failed replay op still reported tree mutations",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply",
      "role": "violation"
    },
    "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION": {
      "description": "applied replay op did not consume its primary target",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply",
      "role": "violation"
    },
    "REPLAY_SKIPPED_OP_MUTATED_TREE": {
      "description": "skipped replay op still reported tree mutations",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply",
      "role": "violation"
    },
    "REPLAY_UNKNOWN_MUTATION_OUTCOME": {
      "description": "replay mutation event carried an outcome label outside the registered outcome sets",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "grafter",
      "phase": "apply",
      "role": "violation"
    },
    "RUNTIME.VIOLATION": {
      "description": "generic runtime contract violation projected through the finding ledger",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "phase_result",
      "phase": "phase_result",
      "role": "violation"
    },
    "SCAN.XML_INGEST_CONTINUATION_MERGE_VETO": {
      "description": "a frontend drafting rule kept a content-only paragraph separate instead of folding it into the preceding unterminated numbered item; detail.rule_id names the frontend rule, detail.snippet the paragraph text",
      "enforcement": "info",
      "family": "audit",
      "owner": "xml_ingest",
      "phase": "xml_ingest",
      "role": "observation"
    },
    "SCAN.XML_INGEST_DROPPED_CHILD": {
      "description": "a source XML child element was dropped during XML→IR ingest because its tag is not a known structural/leaf/table kind and its text collapsed to empty; detail.tag/detail.snippet witness it",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "xml_ingest",
      "phase": "xml_ingest",
      "role": "observation"
    },
    "SCAN.XML_INGEST_POSITIONAL_LABEL": {
      "description": "an unlabelled subsection/paragraph was assigned a positional label by enumeration order during ingest (identity is positional, not intrinsic); detail.kind/detail.assigned_label witness the guess",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "xml_ingest",
      "phase": "xml_ingest",
      "role": "observation"
    },
    "SCAN.XML_INGEST_STRUCTURAL_REPAIR": {
      "description": "an ingest structural-repair heuristic re-parented or merged tree shape on a regex/letter-sequence guess; detail.repair names the rule",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "xml_ingest",
      "phase": "xml_ingest",
      "role": "observation"
    },
    "SCAN.XML_INGEST_UNKNOWN_TAG": {
      "description": "an XML tag encountered during ingest has no mapped IRNodeKind; detail.tag carries the offending tag for a class→kind mapping fix",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "xml_ingest",
      "phase": "xml_ingest",
      "role": "observation"
    },
    "SCHED.WINDOW_UNMATERIALIZED": {
      "description": "a temporary legal-effect window (effective..expires) on the replay output is NOT materialized as a version interval and is NOT carried as a typed residual: a disjoint window the document-order fold left unmaterialized, surfaced not silently dropped",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "fi_schedule_window_totality",
      "phase": "schedule_window_totality",
      "role": "observation"
    },
    "SCOPE.OVERLAP_WITHOUT_DISJOINT_SCOPE": {
      "description": "two co-effective versions at one address remain on the same selection frontier after source-local sequence precedence, with distinct content and NO disjoint scope predicate admits the overlap: the selection winner would depend on list order, not a proved legal precedence or a scope distinction, surfaced not silently order-resolved",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "fi_scope_lattice_totality",
      "phase": "scope_lattice_totality",
      "role": "observation"
    },
    "SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE": {
      "description": "abridged base omits a whole chapter span no amendment body restates; its delta-touched provisions diverge from the oracle by construction, not by replay fault",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "chapter_seed",
      "phase": "execute_replay_plan",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_BASE_PAIR_BOUND": {
      "description": "operation and payload expressions were joined at the replay-plan base-source seam",
      "enforcement": "info",
      "family": "audit",
      "owner": "expression_lane",
      "phase": "execute_replay_plan",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_BASE_PAIR_CONTRADICTION": {
      "description": "paired base expressions disagree on typed section coverage; the payload realization is not proved",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "execute_replay_plan",
      "role": "obligation"
    },
    "SOURCE.EXPRESSION_BASE_STRUCTURE_DIVERGENCE": {
      "description": "paired base expressions have matching section coverage but divergent typed direct-unit structure",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "execute_replay_plan",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_OPERATION_ONLY_GAP": {
      "description": "selected payload expression is absent; only typed payload-free operations were retained",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "process_muutoslaki",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_PAIR_BOUND": {
      "description": "operation and payload expressions were joined at the typed source-model payload seam",
      "enforcement": "info",
      "family": "audit",
      "owner": "expression_lane",
      "phase": "process_acquisition",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_PAIR_CITATION_CORRECTION": {
      "description": "one operation-expression citation disagreed with the exact paired payload citation and was admitted only after exact-parent proof",
      "enforcement": "info",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "process_acquisition",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_PAIR_CONTRADICTION": {
      "description": "paired source expressions disagree on typed section coverage; the payload realization is not proved",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "process_acquisition",
      "role": "obligation"
    },
    "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE": {
      "description": "paired source expressions have matching section coverage but divergent typed direct-unit structure",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "process_acquisition",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_PAIR_STRUCTURE_RECONCILED": {
      "description": "the typed source-model profile reconciled a raw paired-expression unit-shape difference",
      "enforcement": "info",
      "family": "audit",
      "owner": "expression_lane",
      "phase": "process_acquisition",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_PAYLOAD_BINDING": {
      "description": "an expression-local payload realization was validated at a typed source seam",
      "enforcement": "info",
      "family": "audit",
      "owner": "expression_lane",
      "phase": "process_acquisition",
      "role": "observation"
    },
    "SOURCE.EXPRESSION_SOURCE_MISSING": {
      "description": "a payload-bearing operation was withheld because the selected expression source is absent",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "expression_lane",
      "phase": "process_muutoslaki",
      "role": "obligation"
    },
    "SURFACE.ORPHAN_ENTITY_NODE": {
      "description": "a surface entity-handle node (legal_work_entity/term_symbol_entity/legal_address_entity/actor_entity) appears in no edge endpoint — an entity node with no covering edge, surfaced not left uncovered",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "fi_surface_totality",
      "phase": "surface_totality",
      "role": "observation"
    },
    "SURFACE.TOKEN_REALIZATION_GAP": {
      "description": "a source token reached NO typed destination bucket: the four Pro-D2 partition classes (owned/benign_uninterpreted/typed_residual/unowned_violation) do not sum to total_tokens — a silently-dropped (or double-counted) token",
      "enforcement": "warn",
      "family": "violation",
      "owner": "fi_surface_totality",
      "phase": "surface_totality",
      "role": "observation"
    },
    "TEMPORAL.DECREE_SET_COMMENCEMENT_UNRESOLVED": {
      "description": "commencement is decree-set (asetuksella säädettävänä ajankohtana); recorded as a commencement-resolution frontier, not a whole-law expiry bound",
      "enforcement": "info",
      "family": "audit",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TEMPORAL.DUPLICATE_OPERATION_GROUP_EXPIRY_COALESCED": {
      "description": "multiple source operation rows emitted one identical operation-group expiry fact and were conserved in one typed coalescence account",
      "enforcement": "info",
      "family": "audit",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "TEMPORAL.DURATION_ARITHMETIC_AUTHORITY_MISSING": {
      "description": "duration-form whole-law validity outside the pinned 150/1930 §3 year/month rule's input domain (non-commencement anchor, unsupported unit, or unparseable period); the end is never computed ad hoc",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.DURATION_COMMENCEMENT_UNRESOLVED": {
      "description": "duration-form whole-law validity recognised but the commencement it runs from is unresolved (decree-set, unstated, or ambiguous); the pinned arithmetic authority cannot supply missing commencement facts",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.EVENT_BOUND_OUT_OF_DOCTRINE": {
      "description": "whole-law validity ends at a substantive event not discernible from the statute gazette; outside the blessed event-bound drafting pattern, never guessed",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.EVENT_BOUND_RESOLVER_MISSING": {
      "description": "whole-law validity ends at a statute-gazette-discernible event (another instrument's entry into force); the cross-document resolver is not yet implemented",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.EXPIRY_CANDIDATE_SUPPRESSED_NON_COMMENCEMENT_CONTEXT": {
      "description": "expiry-shaped clause without a parseable date or commencement marker was suppressed as a body-text false positive (audit trail for the commencement-context guard)",
      "enforcement": "info",
      "family": "audit",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TEMPORAL.FIXED_TERM_EXPIRY_AMBIGUOUS": {
      "description": "two conflicting whole-law fixed-term bounds share an effective date; the governing validity end is ambiguous",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.FIXED_TERM_EXPIRY_ANAPHORA_AMBIGUOUS": {
      "description": "anaphoric year-end expiry ('sanotun vuoden loppuun') has multiple plausible same-sentence antecedent years; the bound must not be guessed",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE": {
      "description": "whole-law fixed-term expiry clause recognised but its validity date could not be parsed; a live answer would be unsafe",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.FIXED_TERM_LATE_EXTENSION_GAP": {
      "description": "fixed-term extension took effect only after the prior bound had lapsed, creating a deterministic gap-then-revival period",
      "enforcement": "warn",
      "family": "audit",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TEMPORAL.NON_EXPIRY_VALIDITY_TEXT_SUPPRESSED": {
      "description": "validity-shaped text does not predicate validity of the act itself (referential incorporation, qualifier, or another subject); suppressed as a non-candidate with audit trail",
      "enforcement": "info",
      "family": "audit",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TEMPORAL.OPERATION_GROUP_EXPIRY_REPRESENTATIVE_UNRESOLVED": {
      "description": "equal maximal compatibility keys leave no intrinsic operation-group expiry representative; all input events remain retained",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "obligation"
    },
    "TEMPORAL.POSSIBLE_EXPIRY_TEXT_UNSUPPORTED": {
      "description": "weak textual hint of a validity period without a recognised whole-law expiry clause",
      "enforcement": "info",
      "family": "audit",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TEMPORAL.SCOPED_FIXED_TERM_EXPIRY_UNSUPPORTED": {
      "description": "chapter/section-scoped fixed-term expiry detected; v1 does not lift scoped bounds into statute-level validity",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TEMPORAL.SOURCE_IMPOSSIBLE_DATE": {
      "description": "source states a calendar-impossible validity end date; a candidate normalization is recorded but never used without a statute-gazette correction or manual attestation",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "obligation"
    },
    "TEMPORAL.START_ONLY_NOT_EXPIRY_BOUND": {
      "description": "start-only validity statement with no end marker; a commencement fact, not an expiry bound",
      "enforcement": "info",
      "family": "audit",
      "owner": "fixed_term_expiry",
      "phase": "fixed_term_expiry",
      "role": "observation"
    },
    "TIME.ACTIVATION_RULE_INPUT_SKIPPED": {
      "description": "typed temporal input was skipped because it does not lower to an ActivationRule",
      "enforcement": "warn",
      "family": "audit",
      "owner": "temporal_lowering",
      "phase": "temporal_lowering",
      "role": "observation"
    },
    "TIME.AMENDMENT_COMMENCEMENT_SCOPE_UNRESOLVED": {
      "description": "typed commencement input has unresolved amendment-wide scope",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.AMENDMENT_EFFECTIVE_DATE_UNRESOLVED": {
      "description": "typed fixed commencement lacks source-model execution authority",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.CANDIDATE_IDENTITY_UNRESOLVED": {
      "description": "amendment timeline candidates were withheld because their operation identities are blank or duplicated",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "admit_final_timeline_candidates",
      "phase": "temporal_postprocessing",
      "role": "obligation"
    },
    "TIME.COMPLEX_AMENDMENT_COMMENCEMENT_UNRESOLVED": {
      "description": "law-wide commencement is phased or complex and cannot be reduced to one date",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY": {
      "description": "typed source loci claim incompatible amendment commencement rules",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.CONTENT_DRIFT": {
      "description": "section exists in both replay state and timeline but their text content differs",
      "enforcement": "warn",
      "family": "violation",
      "owner": "consistency",
      "phase": "check_consistency",
      "role": "observation"
    },
    "TIME.CONTINGENT_EFFECTIVE_DATE": {
      "description": "effective date is contingent/non-deterministic (coarse umbrella)",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.CROSS_SOURCE_COMMENCEMENT_TRIGGER_ADMITTED": {
      "description": "a later instrument exactly identified a pending amendment version and supplied its fixed commencement date",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.EE_SNAPSHOT_INTRINSIC_FACT_COALESCED": {
      "description": "Estonia post-apply compatibility emissions for one intrinsic timeline snapshot fact were conserved in one typed coalescence account",
      "enforcement": "info",
      "family": "audit",
      "owner": "estonia.grafter",
      "phase": "temporal_postprocessing",
      "role": "observation"
    },
    "TIME.EMPTY_SAME_DAY_INTERVAL": {
      "description": "timeline contains a zero-length same-day effective/expiry interval",
      "enforcement": "warn",
      "family": "audit",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.ENTRY_INTO_FORCE_AUTHORITY_UNRESOLVED": {
      "description": "source-present entry-into-force construction failed typed qualification",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.ENTRY_INTO_FORCE_LEGACY_COMPATIBILITY_DEFERRED": {
      "description": "entry-into-force family remains on an explicit non-authoritative compatibility owner",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.ESTIMATED_EFFECTIVE_DATE": {
      "description": "effective date was estimated from text or publication metadata",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.MATERIALIZATION_BASE_IDENTITY_MISSING": {
      "description": "base-less PIT materialization used the compatibility statute-id placeholder because no authoritative base statute identity was provided",
      "enforcement": "warn",
      "family": "audit",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.MISSING_EFFECTIVE_DATE": {
      "description": "no explicit effective date available",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "barrier"
    },
    "TIME.RENUMBER_DESTINATION_PAYLOAD_ROOT_MISMATCH": {
      "description": "a typed renumber destination payload does not match its exact destination root",
      "enforcement": "hard_fail",
      "family": "violation",
      "owner": "timeline",
      "phase": "timeline",
      "role": "violation"
    },
    "TIME.RENUMBER_SOURCE_BOUND_FROM_ACTIVE_ANCESTOR": {
      "description": "an absent exact renumber source was bound to a uniquely resolved descendant of its nearest active ancestor snapshot",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.RENUMBER_SOURCE_BOUND_FROM_MIGRATION_HISTORY": {
      "description": "an absent exact renumber source was bound through a unique typed predecessor migration chain",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.RENUMBER_SOURCE_SHADOWED_BY_ACTIVE_ANCESTOR": {
      "description": "an exact renumber source was superseded by a uniquely resolved active ancestor descendant named by the op's typed target-version dependency",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.RESOLVED_CONTINGENT_EFFECTIVE_DATE": {
      "description": "contingent commencement was resolved from a separate commencement-law witness",
      "enforcement": "warn",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.RETROACTIVE_EFFECTIVE_DATE_AUTHORITY": {
      "description": "proved fixed effective date precedes the source act issue date",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SAME_MOMENT_TARGET_VERSION_DEPENDENCY_APPLIED": {
      "description": "same-effective-date operations were ordered by an explicit typed target-version dependency",
      "enforcement": "warn",
      "family": "ambiguity",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SAME_MOMENT_TARGET_VERSION_DEPENDENCY_NEW_INSERT_INDEPENDENT": {
      "description": "a source-owned INSERT created a new target under cited scope without a cited producer for that new target",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SAME_WAVE_MIGRATION_DESTINATION_BOUND": {
      "description": "an absent exact replacement target was bound to a uniquely witnessed same-wave migration destination",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SAME_WAVE_RENUMBER_TRANSIT_LINEAGE_SELECTED": {
      "description": "an exact incoming renumber snapshot was selected over the outgoing tombstone that closes the transit address's pre-wave occupant",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SAME_WAVE_RENUMBER_VACATED_DESTINATION_SELECTED": {
      "description": "an exact incoming renumber snapshot was selected over the same-operation vacancy tombstone at its destination",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SCOPED_COMMENCEMENT_REFUSED": {
      "description": "scoped commencement could not be fully established, so the amendment was withheld",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "process_temporal_postprocessing",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.SCOPED_COMMENCEMENT_SOURCE_BOUNDARY": {
      "description": "an untagged enacted commencement unit was bound to its source and payload boundary",
      "enforcement": "info",
      "family": "audit",
      "owner": "source_model",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SCOPED_TEMPORAL_EVENT_GROUP_MIGRATION": {
      "description": "a frontend temporal event was rebound to the unique operation selected by a scoped commencement rewrite",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.SECTION_NO_TIMELINE": {
      "description": "section present in PIT-materialized replay state has no corresponding timeline entry",
      "enforcement": "warn",
      "family": "violation",
      "owner": "consistency",
      "phase": "check_consistency",
      "role": "observation"
    },
    "TIME.SELECTED_ADDRESS_FILTERED_FROM_ACTIVE_SET": {
      "description": "a selected PIT address was removed from the active set by a named filter; the issue is the rejected-lane receipt and is not a tombstone",
      "enforcement": "warn",
      "family": "audit",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.TARGET_BOUND_FROM_ACTIVE_ANCESTOR": {
      "description": "an absent exact target was bound to a uniquely resolved descendant of its nearest active ancestor snapshot through transparent carriers",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "timeline",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.TARGET_STATE_COMMENCEMENT_EXCLUDED": {
      "description": "typed commencement text governs target legal state and is excluded from amendment-wide time",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.TEMPORARY_SCOPE_UNRESOLVED": {
      "description": "the johtolause marks something temporary but no temporary target was read; no operation was tagged temporary for that mention",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "obligation"
    },
    "TIME.TIMELINE_EXECUTION_ISSUE": {
      "description": "timeline execution emitted a blocking typed issue; detail.rule_id carries the exact issue code",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "timeline",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.TIMELINE_NO_SECTION": {
      "description": "timeline entry has no corresponding section in PIT-materialized replay state",
      "enforcement": "warn",
      "family": "violation",
      "owner": "consistency",
      "phase": "check_consistency",
      "role": "observation"
    },
    "TIME.TRIGGER_COVERAGE_INCOMPLETE": {
      "description": "cannot certify whether commencement trigger has been resolved — source coverage incomplete",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "obligation"
    },
    "TIME.TYPED_COMMENCEMENT_EVENT_DUPLICATE_EQUIVALENT": {
      "description": "an equivalent typed commencement event already owned the canonical operation group",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED": {
      "description": "byte-qualified law-wide commencement was lowered onto its canonical operation group",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.TYPED_EFFECTIVE_DATE_AUTHORITY": {
      "description": "fixed effective date was proved by a parser-owned, byte-anchored source clause",
      "enforcement": "info",
      "family": "audit",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "observation"
    },
    "TIME.UNRESOLVED_COMMENCEMENT_TRIGGER": {
      "description": "commencement depends on external trigger (decree/condition) not yet resolved",
      "enforcement": "strict_fail",
      "family": "ambiguity",
      "owner": "compile_result",
      "phase": "timeline",
      "role": "barrier"
    },
    "TIME.UNRESOLVED_TEMPORARY_EXPIRY": {
      "description": "VÄLIAIKAINEN amendment has no parseable expiry date; version emitted as temporary without expiry",
      "enforcement": "warn",
      "family": "source_pathology",
      "owner": "frontend_compile",
      "phase": "frontend_compile",
      "role": "observation"
    },
    "UNEXPECTED_PHASE_FAILURE": {
      "description": "An unexpected exception was caught and swallowed by lawvm.core.named_swallow at a rule_id-named recovery site. The swallowed exception_type, exception_message, and the truncated (~400 char) clause_text are embedded in detail so triage does not require re-running extraction. AGENTS.md §1.10: the swallow is witnessed (not silent); the typed obligation MUST be reviewed before treating the recovered output as valid.",
      "enforcement": "strict_fail",
      "family": "recovery",
      "owner": "named_swallow",
      "phase": "recovery",
      "role": "obligation"
    },
    "WAIST.HANDOFF_PARITY_SOURCE_TO_TOKEN": {
      "description": "source->token handoff parity break: the source span consumed by tokenization (total_tokens) does not equal owned+typed_residual+benign+violation (the waist-edge form of SURFACE.TOKEN_REALIZATION_GAP)",
      "enforcement": "warn",
      "family": "violation",
      "owner": "fi_surface_totality",
      "phase": "surface_totality",
      "role": "observation"
    },
    "flattened_sublist_family_warning": {
      "description": "replay output contains a possible flattened sublist family",
      "enforcement": "warn",
      "family": "audit",
      "owner": "replay_lints",
      "phase": "replay_lints",
      "role": "observation"
    },
    "label_sequence_gap_warning": {
      "description": "replay output contains a suspicious legal-unit label sequence gap",
      "enforcement": "warn",
      "family": "audit",
      "owner": "replay_lints",
      "phase": "replay_lints",
      "role": "observation"
    },
    "merge_invariant_violation": {
      "description": "typed merge invariant contract violated after section merge",
      "enforcement": "warn",
      "family": "audit",
      "owner": "merge",
      "phase": "merge",
      "role": "observation"
    },
    "text_duplication_warning": {
      "description": "replay output contains a suspicious duplicated text tract",
      "enforcement": "warn",
      "family": "audit",
      "owner": "replay_lints",
      "phase": "replay_lints",
      "role": "observation"
    },
    "timeline_invariant_violation": {
      "description": "replay timeline invariant violated at materialized PIT",
      "enforcement": "warn",
      "family": "audit",
      "owner": "timeline",
      "phase": "timeline_invariants",
      "role": "observation"
    },
    "uk_effect_table_entry_group_source_column_witness_recovered": {
      "description": "UK table-row lowering recovered an explicit source column for a whole entry-group payload",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "try_lower_table_row_insert",
      "role": "observation"
    },
    "uk_effect_table_entry_row_target_title_this_act_alias_resolved": {
      "description": "UK table-row lowering normalized a source-spelled affected Act title to the table's 'this Act' heading",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "try_lower_table_row_insert",
      "role": "observation"
    },
    "uk_effect_table_source_parent_table_context_recovered": {
      "description": "UK table-row lowering recovered an explicit table carrier from a source-parent instruction naming the same target section",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "try_lower_table_row_insert",
      "role": "observation"
    },
    "uk_replay_contextual_word_anchor_kind_normalized": {
      "description": "UK replay applied a contextual word patch after normalizing the source anchor kind to the parsed child kind",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    },
    "uk_replay_table_entry_group_source_column_resolved": {
      "description": "UK replay resolved a whole entry-group payload through its exact source-named table column",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    },
    "uk_replay_table_entry_row_anchor_prefix_exact_resolved": {
      "description": "UK replay preferred a unique source-owned table-entry cell whose anchor was bounded at the cell prefix",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    },
    "uk_replay_text_match_punctuation_space_normalized": {
      "description": "UK replay applied a text patch after normalizing citation punctuation spacing in the effect-feed match text",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    },
    "uk_replay_text_match_quote_shape_normalized": {
      "description": "UK replay applied a source-owned terminology-table text patch after proving a unique preimage whose only surface drift was straight versus curly quote shape",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    },
    "uk_replay_text_match_whitespace_elision_normalized": {
      "description": "UK replay applied a text patch after proving a unique source-whitespace elision in the target XML surface",
      "enforcement": "warn",
      "family": "recovery",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    },
    "uk_replay_text_patch_preimage_drift": {
      "description": "UK replay skipped a text patch because an earlier same-target text patch changed the target preimage",
      "enforcement": "strict_fail",
      "family": "source_pathology",
      "owner": "uk_legislation",
      "phase": "UKReplayExecutor.apply_op",
      "role": "observation"
    }
  },
  "schema": "lawvm.viewer.finding_catalog.v1"
};
