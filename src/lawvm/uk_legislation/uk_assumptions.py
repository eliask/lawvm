"""United Kingdom (UK) declared-assumption register — the hand-curated, root-committed set.

Sibling of :mod:`lawvm.finland.fi_assumptions` and :mod:`lawvm.sweden.se_assumptions`.
The UK compiler's declared NON-guarantees, as typed
:class:`~lawvm.core.assumption_register.AssumptionRegister` objects rather than
prose scattered across ``notes/UK_REPLAY_REGIME_CONTRACT.md`` § 6,
``notes/UK_HARD_CANARY_FRONTIER.md``, ``notes/MANUAL_COMPILATION_CLAIMS.md``, and
the AGENTS.md § 0 manual-compilation frontier catalogue.

WHY UK specifically. UK is an experimental lane (per ``README.md``). Its
production path is effects-assisted replay against legislation.gov.uk's *current*
consolidated oracle, with two load-bearing frontiers: (1) the ideal
``source_first_enacted_base`` lane does not yet exist — the running lane is
``effects_assisted_replay`` + ``oracle_alignment_adapter`` + ``current_pair_benchmark``
(``notes/UK_REPLAY_REGIME_CONTRACT.md`` § 3); (2) law.com's oracle is single-version
(no PIT historical snapshots), so replay-vs-oracle drift rows are typed frontier
residuals, not fidelity failures. On top of that, AGENTS.md § 0 declares an entire
family of manual-compilation frontier rows (savings/exceptions, contingent
commencement, point-in-time selection, cross-act placement, span-vs-enumeration
ambiguity) where the source does not deterministically specify the result — replay
declines the op rather than guessing the boundary. UK's dormant-checker-probe wires
(materialization-totality, per-op mutation-boundary, identity, lineage, temporal,
overlay, and citation checks) emit observation-only ``uk_replay_*_observed``
adjudications.  A typed UK strict-profile carrier and recovery-branch gates now
exist, but the fold-exit probes are deliberately not yet blocking (see
).

These data-ceiling facts sit underneath every UK replay-vs-oracle agreement claim
the status docs carry as prose; this register makes each a checkable root-committed
object so a missing or surplus declared non-guarantee is detectable, not folklore.

WHAT THIS DOES **NOT** YET DO (honesty boundary — see the core module docstring):
v0 is HAND-CURATED. It does not auto-discover assumptions from prose or scan the
suite's ``xfail`` markers. ``expires_when`` is human-readable, not machine-evaluable.
The root is wired into the UK typed divergence dossier/account as detached
evidence; broader pack-manifest integration remains open. The UK
``notes/UK_*.md`` specs are not in
:data:`~lawvm.core.must_trace.MUST_TRACE_IN_SCOPE_FILES` (UK specs use lowercase
``must`` only — —
so adding them yields zero matches; deliberate deferral).

The six entries below encode the six load-bearing UK non-guarantees:

1. **Effects-assisted + oracle-alignment lane is not source-first.** The
   ``--source-first-candidate`` preset marks the cleanest currently-expressible
   lane inside the present runtime; it does NOT produce the ideal
   ``source_first_enacted_base`` lane. Disabling ``--oracle-alignment`` does not
   yet remove every oracle dependency from the UK stack overall
   (``notes/UK_REPLAY_REGIME_CONTRACT.md`` § 6).

2. **Devolved whole-Act repeal territorial-extent slicing is unmaterialised.** A
   Scottish/Welsh/NI instrument that repeals "the Act" only repeals it as it
   extends to that territory. UK does not materialise territorial-extent slices,
   so a UK-wide whole-Act repeal would silently delete the surviving England-and-
   Wales text; the guard blocks lowering and classifies the row as
   ``non_textual_or_out_of_scope`` — permanent frontier until a territorial-extent
   replay model exists. The effects-feed extent witnesses are now preserved and
   audited by temporal_extent_totality_probe.py; that accounting does not
   create the missing per-territory legal-state slices.

3. **AGENTS.md § 0 manual-compilation frontier rows are doctrine-unresolved.**
   Savings/exceptions, contingent commencement, point-in-time selection, cross-
   act placement, span-vs-enumeration ambiguity: the source does not
   deterministically specify the result, so replay declines the op until a
   validated claim owns the boundary. The generic catch-all family
   ``uk_manual_frontier_unclassified`` is the witness.

4. **UK strict-profile has an opt-in post-fold dossier gate, but is not the
   default.**
   ``UkStrictProfile`` and ``UK_INGESTION_V1`` exist, and named gates are
   consumed by the UK's pre-apply recovery branches (crossheading, schedule
   note, heading facet, definition targets, savings-qualified repeal, devolved
   extent, whole-Act, and definition-child insertion).  The independent
   fold-exit probes (``mutation_boundary_per_op_probe.py``,
   ``materialization_totality_probe.py``, identity, lineage, temporal,
   overlay, citation, and attestation probes) still emit non-blocking
   ``uk_replay_*_observed`` adjudications.  The remaining gap is an explicit
   `LAWVM_UK_STRICT_PROFILE=uk_ingestion_v1_dossier` now runs the selected
   hard-invariant probes and emits a blocking
   `uk_replay_strict_dossier_rejected` record (and raises a typed rejection)
   without undoing or authorizing a landed mutation. The ordinary
   `uk_ingestion_v1` profile and the default lane remain observation-only;
   wrapper-placement and source temporal/extent residuals are deliberately not
   in the strict allowlist yet.

5. **No fixed-term-expiry temporal model.** A statute subject to a sunset /
   fixed-term-expiry clause has a temporal validity bound that expires the
   whole Act at a future date unless extended. Finland has
   :mod:`lawvm.finland.fixed_term_expiry` (which emits the
   ``TEMPORAL.EXPIRY_CANDIDATE_SUPPRESSED_NON_COMMENCEMENT_CONTEXT`` finding at
   ``core/observation_registry.py:959``); UK has no analogue — a UK sunset-
   clause instrument has no compile-time-recognised expiry bound, so replay
   will materialise it as perpetually in force past its expiry date. The
   effects-feed date/extent ledger now records missing and prospective source
   dates explicitly, but it is not a fixed-term validity-bound model.

6. **Lineage migration is only partially emitted for repeal/reinsert cycles.**
   AGENTS.md §2.8 requires frontends to emit ``MigrationEvent`` records for
   moves, renumbers, same-label rebirths, native-vs-migrated collisions, and
   repeal/reinsert cycles so core can carry provision identity through PIT
   windows. UK records ``MutationEvent`` (a richer-but-different structural-
   mutation ledger at ``lawvm.core.mutation_events``) populated per-apply from
   ``replay_state.py:_record_*_mutation_event``. The normal replay fold now
   projects renumbered paths and path-changing replacements through
   ``uk_migration_events.derive_uk_migration_events`` and passes that typed
   projection to core timeline/lineage consumers. The projection is still
   emit-only: it does not yet pair same-label repeal/reinsert births, carry
   effective dates, persist a lineage ledger into PIT materialization, or make
   identity findings strict. The
   ``uk_effect_repeal_no_double_entry_duplicate_rejected`` witness guards a
   second repeal of the same eid (the no-double-entry half), but the no-revive
   half — the inference that a successor repeal of repealing-Act Y does not
   revive repealed-Act X — is not modelled.
"""

from __future__ import annotations

from lawvm.core.assumption_register import AssumptionRegister


def build_uk_assumption_register() -> tuple[AssumptionRegister, ...]:
    """The United Kingdom declared non-guarantees, hand-curated for v0.

    Returned as a sorted-stable tuple so :func:`assumption_register_root`
    yields one deterministic checkable root for the UK declared-assumption set.
    Mirrors :func:`lawvm.finland.fi_assumptions.build_fi_assumption_register`
    and :func:`lawvm.sweden.se_assumptions.build_se_assumption_register`.
    """
    return (
        AssumptionRegister(
            kind="parser_incomplete",
            scope=(
                "UK replay-regime lane: the production path is "
                "`effects_assisted_replay` + `oracle_alignment_adapter` + "
                "`current_pair_benchmark` (notes/UK_REPLAY_REGIME_CONTRACT.md "
                "§ 3). The ideal `source_first_enacted_base` lane does NOT yet "
                "exist; `--source-first-candidate` marks the cleanest currently-"
                "expressible candidate lane inside the present runtime "
                "architecture, NOT the ideal lane. Disabling `--oracle-"
                "alignment` does not yet remove every oracle dependency from "
                "the UK stack overall (notes/UK_REPLAY_REGIME_CONTRACT.md "
                "§ 6) — replay-time mutation is oracle-blind for repeal "
                "semantics, but residual oracle-lane cleanup remains."
            ),
            effect="qualifies",
            expires_when=(
                "the `source_first_enacted_base` lane is operationally built "
                "(semantic replay lane separated from oracle-alignment adapter, "
                "evidence-bundle cache made regime-aware so cached UK bundles "
                "cannot silently cross replay lanes) AND the residual oracle-"
                "lane cleanup is completed (the remaining summary/docs "
                "tightening notes/UK_REPLAY_REGIME_CONTRACT.md § 6 enumerates)."
            ),
            public_message=(
                "LawVM does NOT guarantee that a UK `--source-first-candidate` "
                "run is the ideal source-first semantic lane. It is the cleanest "
                "currently expressible candidate lane inside the present runtime "
                "architecture — effects-assisted replay with metadata backfill "
                "disabled and oracle-alignment adapter disabled at replay time, "
                "but not yet a fully oracle-independent source-first base. The "
                "oracle-alignment adapter runtime does NOT remove every oracle "
                "dependency from the UK stack overall; the residual cleanup is "
                "tracked as a declared boundary, not a solved separation."
            ),
            witness_rule_id="uk_oracle_eid_alignment_adapter",
            finding_refs=(
                "notes/UK_REPLAY_REGIME_CONTRACT.md::§3 Current Reality",
                "notes/UK_REPLAY_REGIME_CONTRACT.md::§6 Current Runtime Separation",
                "notes/UK_REPLAY_REGIME_CONTRACT.md::§7 Current Source-First Candidate Rule",
            ),
        ),
        AssumptionRegister(
            kind="doctrine_unresolved",
            scope=(
                "UK devolved whole-Act repeal territorial-extent slicing: a "
                "Scottish/Welsh/NI instrument that repeals 'the Act' only "
                "repeals it as it extends to that territory. The lowering guard "
                "`uk_effect_devolved_whole_act_repeal_extent_limited_rejected` "
                "(effect_target_prelude.py:522) blocks the whole-Act repeal; "
                "the manual-frontier classifier routes the row to "
                "`uk_manual_frontier_devolved_extent_limited_repeal_out_of_scope` "
                "as `non_textual_or_out_of_scope`. UK does NOT materialise "
                "territorial-extent slices; a UK-wide whole-Act repeal would "
                "silently delete the surviving England-and-Wales text (the §0 "
                "forbidden over-repeal direction). The source-effect ledger "
                "preserves AffectingEffectsExtent, AffectedExtent, and "
                "AffectingTerritorialApplication as evidence, but does not "
                "promote them to territorial legal-state slices."
            ),
            effect="outside_claim",
            expires_when=(
                "a territorial-extent-aware replay model that materialises the "
                "E&W / Scotland / Wales / NI extent slices of a UK-wide Act lands "
                "and the devolved-whole-Act repeal becomes a per-extent deterministic "
                "lowering rather than a frontier row."
            ),
            public_message=(
                "LawVM does NOT guarantee a materialised territorial-extent-aware "
                "consolidation. A devolved-instrument whole-Act repeal is outside "
                "claim scope: replay blocks the lowering and records the row as "
                "`non_textual_or_out_of_scope` rather than guessing which territorial "
                "slice to delete. The devolved extent frontier is permanent until a "
                "territorial-extent replay model is implemented."
            ),
            witness_rule_id="uk_manual_frontier_devolved_extent_limited_repeal_out_of_scope",
            finding_refs=(
                "tests/test_uk_devolved_whole_act_repeal_extent.py::"
                "test_devolved_whole_act_repeal_frontier_status_is_out_of_scope",
                "tests/test_uk_devolved_whole_act_repeal_extent.py::"
                "test_uk_wide_si_whole_act_repeal_is_not_devolved_frontier",
                "src/lawvm/uk_legislation/temporal_extent_totality_probe.py::"
                "derive_uk_temporal_extent_dispositions",
                "notes/UK_HARD_CANARY_FRONTIER.md",
            ),
        ),
        AssumptionRegister(
            kind="doctrine_unresolved",
            scope=(
                "UK manual-compilation frontier (AGENTS.md § 0): savings/"
                "exceptions, contingent commencement, point-in-time selection, "
                "cross-act placement, span-vs-enumeration ambiguity. The source "
                "does NOT deterministically specify the post-amendment result, "
                "so replay declines the op rather than guessing the savings "
                "scope or affect boundary. The generic catch-all classifier "
                "`uk_manual_frontier_unclassified` (frontier_work_items.py:774) "
                "is the residual that records rows the frontier families did not "
                "individually name; the manual_compile_candidate rows are "
                "promise-to-claim work-items, not compile failures."
            ),
            effect="qualifies",
            expires_when=(
                "a validated manual-claim resolves the row's frontier (savings "
                "scope enumerated, commencement trigger resolved, cross-act "
                "placement proven) — each row climbs the "
                "source-witness→candidate→execution-authorization→replay-proof "
                "promotion chain through a deliberate proof boundary; the "
                "manual-compilation frontier is per-row, not a global unlock."
            ),
            public_message=(
                "LawVM does NOT guarantee that a UK manual-compilation frontier "
                "row will become deterministic lowering. The source text does "
                "not deterministically specify the result (savings scope, "
                "contingent commencement trigger, cross-act placement); replay "
                "declines the op and emits a typed manual_compile_candidate "
                "finding instead. Over-retention is the safe wrong; over-repeal "
                "is the forbidden one (AGENTS.md § 0)."
            ),
            witness_rule_id="uk_manual_frontier_unclassified",
            finding_refs=(
                "AGENTS.md::§0 Prime Directive",
                "notes/MANUAL_COMPILATION_CLAIMS.md",
                '::§6',
            ),
        ),
        AssumptionRegister(
            kind="parser_incomplete",
            scope=(
                "UK has a partial strict_profile lane: `UkStrictProfile` "
                "composes the core `StrictProfile` with UK-local "
                "per-recovery-pattern `allows_uk_X` gates consumed inside the "
                "pre-apply branches.  The ordinary profile does not promote "
                "fold-exit probe emissions; the named dossier profile adds a "
                "post-fold admission gate.  The 12 "
                "dormant-checker probes wired at the UK `apply_ops` fold-exit "
                "(`mutation_boundary_per_op_probe` at per-apply, "
                "`materialization_totality_probe`, `identity_intrinsic_probe` "
                "(LS-12/LS-13), `lineage_acyclic_probe` (LS-11), "
                "`commencement_effect_totality_probe` (LS-23), "
                "`overlay_authorization_probe` (D8), "
                "`observation_promoted_to_authority_probe` (D11, "
                "forward-compat no-op), `unknown_attestation_policy_probe` "
                "(D12, forward-compat no-op)) emit NON-BLOCKING "
                "`uk_replay_*_observed` adjudications — observation-only by "
                "default, not strict failures. The dossier profile promotes "
                "only its exact hard-invariant allowlist; a violation that "
                "the probe "
                "could block in FI stays as a recorded observation in UK: the "
                "discipline is disclosing-first (the diagnostic fires, the "
                "ledger records it), while the post-fold dossier gate preserves "
                "the observation and rejects the dossier without changing replay."
            ),
            effect="qualifies",
            expires_when=(
                "the post-fold strict allowlist is expanded to the remaining qualified "
                "probe families and the CLI/session contract makes dossier "
                "profile selection publication-visible. The current gate "
                "already preserves the full finding ledger and rejects the "
                "dossier rather than silently undoing or authorizing an "
                "already-landed mutation."
            ),
            public_message=(
                "LawVM does NOT guarantee that the default UK lane enforces "
                "fold-exit invariants to block. The ordinary UK strict profile "
                "governs named "
                "recovery branches, while the 12 env-gated fold probes remain "
                "observation-only (`uk_replay_*_observed`); v0 is discipline-"
                "disclosing-first-step posture, not full dossier strict-mode enforcement. "
                "A materialization-totality silent-drop, per-op mutation-"
                "boundary escape, identity-intrinsic leak, lineage cycle, "
                "commencement-effect totality shortfall, overlay-authorization "
                "breach, observation-promoted-to-authority breach, or unknown-"
                "attestation-policy cite is RECORDED as an audit event, not a "
                "hard compile failure — UK still needs the explicit post-fold "
                "dossier profile now rejects those listed hard-invariant triggers; "
                "wrapper-placement and source temporal/extent residuals remain "
                "outside the strict allowlist."
            ),
            witness_rule_id="uk_replay_materialization_totality_silent_drop_observed",
            finding_refs=(
                "src/lawvm/uk_legislation/mutation_boundary_per_op_probe.py::module docstring",
                "src/lawvm/uk_legislation/materialization_totality_probe.py::module docstring",
                "src/lawvm/uk_legislation/identity_intrinsic_probe.py::module docstring",
                "src/lawvm/uk_legislation/lineage_acyclic_probe.py::module docstring",
                "src/lawvm/uk_legislation/commencement_effect_totality_probe.py::module docstring",
                "src/lawvm/uk_legislation/overlay_authorization_probe.py::module docstring",
                "src/lawvm/uk_legislation/observation_promoted_to_authority_probe.py::module docstring",
                "src/lawvm/uk_legislation/unknown_attestation_policy_probe.py::module docstring",
                "src/lawvm/uk_legislation/strict_fold_exit_gate.py::enforce_uk_strict_dossier",
                "tests/test_uk_strict_fold_exit_gate.py::test_strict_profile_rejects_known_probe_trigger_on_production_fold",
                "tests/test_uk_mutation_boundary_per_op_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_materialization_totality_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_identity_intrinsic_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_lineage_acyclic_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_commencement_effect_totality_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_overlay_authorization_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_observation_promoted_to_authority_probe.py::test_probe_disabled_by_default",
                "tests/test_uk_unknown_attestation_policy_probe.py::test_probe_disabled_by_default",
            ),
        ),
        AssumptionRegister(
            kind="parser_incomplete",
            scope=(
                "UK fixed-term-expiry (sunset-clause) temporal model is absent. "
                "Finland has `lawvm.finland.fixed_term_expiry` which extracts "
                "StatuteValidityBound from Finnish `voimaantulosäännös` clauses "
                "and emits the registered "
                "`TEMPORAL.EXPIRY_CANDIDATE_SUPPRESSED_NON_COMMENCEMENT_CONTEXT` "
                "finding (core/observation_registry.py:959). UK has NO analogue: "
                "no `fix_term_expiry`/`statute_validity_bound` builder, no "
                "core/observation_registry row keyed on a UK sunset rule. A UK "
                "instrument subject to a sunset clause expires silently past its "
                "expiry date because the temporally-aware expiry filter has no "
                "input row to act on — replay materialises it in force at "
                "post-expiry PIT dates. The source-effect temporal ledger is "
                "date/commencement accounting only; it does not infer a "
                "whole-statute expiry bound."
            ),
            effect="qualifies",
            expires_when=(
                "a UK analogue of fixed_term_expiry lands — extracting a "
                "StatuteValidityBound from the UK instrument's sunset-clause "
                "provisions (per the FI pattern at "
                "fixed_term_expiry.py:65) and emitting the cross-jurisdiction "
                "`TEMPORAL.EXPIRY_CANDIDATE_SUPPRESSED_NON_COMMENCEMENT_CONTEXT` "
                "finding_kind from UK replay."
            ),
            public_message=(
                "LawVM does NOT guarantee fixed-term-expiry-aware temporal "
                "filtering for UK legislation. A UK statute subject to a sunset "
                "clause has no compile-time-recognised expiry bound; replay will "
                "materialise it as perpetually in force past its sunset date. "
                "The fixed_term_expiry temporal machinery is FI-only today."
            ),
            witness_rule_id=(
                "TEMPORAL.EXPIRY_CANDIDATE_SUPPRESSED_NON_COMMENCEMENT_CONTEXT"
            ),
            finding_refs=(
                "src/lawvm/core/observation_registry.py:959",
                "src/lawvm/finland/fixed_term_expiry.py:65",
                "src/lawvm/uk_legislation/temporal_extent_totality_probe.py::"
                "derive_uk_temporal_extent_dispositions",
                "AGENTS.md::§2.7 Timeline, lineage, identity",
            ),
        ),
        AssumptionRegister(
            kind="doctrine_unresolved",
            scope=(
                "UK repeal/reinsert cycle lineage is only partially emitted. "
                "AGENTS.md §2.8 requires frontends to emit MigrationEvent records "
                "for moves, renumbers, same-label rebirths, native-vs-migrated "
                "collisions, and repeal/reinsert cycles. UK records "
                "MutationEvent (a richer-but-different structural-mutation "
                "ledger at lawvm.core.mutation_events) populated per-apply from "
                "replay_state.py `_record_*_mutation_event` (replace_node / "
                "remove_node / insert_node / renumber_node / children_splice / "
                "descendant_renumber). The normal replay fold captures the "
                "MutationEvent suffix when migration evidence is requested, "
                "projects renumbered_paths and path-changing replacements through "
                "`uk_migration_events.derive_uk_migration_events` into "
                "`lawvm.core.provenance.MigrationEvent`, and passes the typed "
                "projection to `core/timeline.compile_timelines` and "
                "`core/timeline_lineage.check_lineage_acyclic` (LS-11). The "
                "projection remains emit-only and currently lacks effective dates, "
                "same-label rebirth pairing, persisted PIT lineage consumption, "
                "and strict enforcement. The "
                "`uk_effect_repeal_no_double_entry_duplicate_rejected` guard at "
                "repeal_no_double_entry.py:164 covers the no-double-entry half "
                "(a second repeal of the same eid is blocked); the no-revive "
                "half — that a successor repeal of repealing-Act Y does NOT "
                "revive the prior-repealed Act X — is not modelled as a typed "
                "migration event."
            ),
            effect="qualifies",
            expires_when=(
                "the UK MigrationEvent projection is completed into a dated, "
                "persisted lineage ledger: same-label repeal/reinsert pairs and "
                "native-vs-migrated "
                "collisions are source-witnessed, effective dates are carried, "
                "PIT materialization consumes the lineage events, and a UK "
                "strict-profile lane turns cycles/identity conflicts into "
                "blocking findings. The existing "
                "`uk_migration_events.derive_uk_migration_events` projection and "
                "`timeline_lineage.check_lineage_acyclic` observation path are "
                "necessary but not sufficient."
            ),
            public_message=(
                "LawVM does NOT guarantee identity preservation across UK "
                "repeal/reinsert cycles. The UK replay fold records structural "
                "MutationEvents and can project renumber/path-change events into "
                "MigrationEvents for core timeline/lineage checks, but that "
                "projection is not yet a "
                "dated, persisted PIT lineage ledger: same-label rebirth, native-"
                "vs-migrated collisions, no-revive semantics, and strict cycle/"
                "identity enforcement remain open. The no-double-entry guard at "
                "repeal_no_double_entry.py:164 is structural; the no-revive "
                "inference (repeal of repealing-Act does not revive prior-repealed "
                "Act) is not modelled."
            ),
            witness_rule_id="uk_effect_repeal_no_double_entry_duplicate_rejected",
            finding_refs=(
                "AGENTS.md::§2.8 Timeline, lineage, identity",
                "src/lawvm/uk_legislation/repeal_no_double_entry.py:164",
                "src/lawvm/uk_legislation/replay_state.py::_record_"
                "*_mutation_event",
                "src/lawvm/uk_legislation/uk_migration_events.py::"
                "derive_uk_migration_events",
                "src/lawvm/core/mutation_events.py:32 MutationEvent",
                "src/lawvm/core/timeline_lineage.py:228 check_lineage_acyclic",
                "src/lawvm/core/provenance.py:166 MigrationEvent",
            ),
        ),
    )


__all__ = ["build_uk_assumption_register"]
