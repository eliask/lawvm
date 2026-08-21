"""Monotone ratchet over module ROLES: live / test_only_live / dead.

Makes "is this module dead / who consumes it" a committed, CI-enforced FACT
instead of folklore.  Mirrors ``tests/test_deprecated_callsite_ratchet.py``: a
production scanner (``scripts/inventory_module_roles.py``) derives the role of
every ``src/lawvm`` module from the import graph (BFS from the canonical
``[project.scripts]`` entrypoints, augmented with the non-import registry edges),
a committed baseline (``tests/data/module_roles_baseline.json``) snapshots the
``dead`` and ``test_only_live`` populations, and this test FAILS if either
population GROWS.

The gate runs IMPORT-REACH ONLY — it does NOT require the ~900s replay-coverage
census.  It is the cheap, every-CI tier of the module-role mechanism.

Assertions (the design's "highest-ROI first build", §7):
  (a) MONOTONE — the ``dead`` and ``test_only_live`` sets may only SHRINK vs the
      baseline; a NEW dead/test-only module FAILS with the regenerate
      instruction.
  (b) NO-UNEXPLAINED-DEAD — any module classified ``dead`` that is neither in the
      baseline's acknowledged ``dead`` set nor in ``DEAD_ALLOWLIST`` FAILS.
  (c) TRAP FIXTURES — ``qwen_local`` is NOT dead (optional backend), and
      synthetic registry-edge cases exercise the production scan helpers.
"""
import json
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

import pytest
from scripts import inventory_module_roles as _INV

_REPO_ROOT = Path(__file__).resolve().parents[1]

# Modules that are derived-``dead`` for a deliberate reason and not (yet) in the
# baseline.  The monotone rule forbids unowned growth; the explicit frontier
# records below add the owner, expiry, and deletion trigger for any intentional
# exception without widening the baseline.
DEAD_ALLOWLIST: dict[str, str] = {
    # ``lawvm.tools.fi_appendix_vision_screen`` is no longer here — its
    # ``scan_garble`` is now statically imported by ``fi_appendix_structure`` (a
    # CLI-reachable production verifier) to demote A≡B agreed cells/blocks whose
    # agreed text carries a PUA/control/U+FFFD/mojibake signature. That makes it a
    # LIVE production importer, so its DEAD_ALLOWLIST entry was removed (a
    # legitimate one-way ratchet shrink: frontier wired to production).
    "lawvm.core.distribution_manifest": (
        "Distribution/licensing/privacy manifest carriers; exercised by "
        "tests/test_distribution_release_gates.py and release-hygiene stage 7 via "
        "scripts/check_distribution_release_gates.py. Production pack/reliance "
        "binding is intentionally deferred — keep non-authorizing until a "
        "maintained publication consumer imports DistributionManifest."
    ),
    "lawvm.core.required_semantic_gates": (
        "Mandatory semantic-gate needle inventory; exercised by "
        "tests/test_distribution_release_gates.py and release-hygiene stage 7. "
        "Host branch protection stays external; this module only keeps CI/release "
        "owner-file needles from disappearing while checks stay green."
    ),
    "lawvm.tools.fi_appendix_vision_eval": (
        "Phase-3 vision false-graduation validation harness (mutation gold + "
        "Clopper-Pearson bound + live-canary ratchet); exercised by "
        "test_fi_appendix_vision_canary, run manually / in the canary gate — a "
        "validation tool, not a production-pipeline importer by design."
    ),
    "lawvm.core.cross_act_same_moment": (
        "Shared same-moment conflict detector frontier; synthetic coverage exists, "
        "production EE/UK wiring is intentionally deferred to the refactor wave."
    ),
    "lawvm.tools.temporal_holdout": (
        "Offline temporal-holdout experiment/reporting module added with synthetic "
        "coverage; production CLI wiring is intentionally deferred until the "
        "holdout corpus list and runtime budget are settled."
    ),
    # UNITED STATES (#205, EIGHTH + final jurisdiction) anchor manifest is no longer
    # here — the ``--- UNITED STATES ---`` section of ``core.ctsf_gate`` now statically
    # imports ``score_us_real_corpus`` / ``load_us_baseline`` /
    # ``us_anchor_corpus_available`` / ``write_us_baseline`` and folds
    # ``run_us_gate_report`` into the multi-jurisdiction ``run_gate`` exit code, exactly
    # like EE/UK/EU/NZ/SE/NO. That makes it a LIVE production importer, so its
    # DEAD_ALLOWLIST entry was removed (a legitimate one-way ratchet shrink: frontier
    # wired to production). This completes the honest CTSF metric across all 8 frontends.
    # NORWAY / SWEDEN / NEW ZEALAND anchor manifests are no longer here — the
    # ``--- NORWAY ---`` / ``--- SWEDEN ---`` / ``--- NEW ZEALAND ---`` sections of
    # ``core.ctsf_gate`` now statically import ``score_no_real_corpus`` /
    # ``score_se_real_corpus`` / ``score_nz_real_corpus`` (+ availability probes,
    # baseline loaders/writers, and NO's ``run_no_gate_report``) and fold each into
    # the multi-jurisdiction ``run_gate`` exit code, exactly like EE/UK/EU. That makes
    # all three LIVE production importers, so their DEAD_ALLOWLIST entries were removed
    # (a legitimate one-way ratchet shrink: frontier wired to production).
    # #186 CTSF Phase 3: ``ctsf_residual_report`` is no longer here — the new
    # ``core.ctsf_gate`` residual-set-diff gate statically imports it, and the gate
    # is wired into the ``lawvm ctsf-gate`` CLI subcommand, so both modules are now
    # production-reachable (LIVE) from the ``lawvm`` entrypoint. The allowlist entry
    # was removed (a legitimate one-way ratchet shrink: frontier wired to
    # production). ``ctsf_gate`` itself is LIVE from birth (CLI-reachable), never
    # dead, so it needs no allowlist entry.
    "lawvm.uk_legislation.pdf_layout_uk": (
        "UK PDF (#177) C19 marginal-note x-coordinate segmentation — reached only "
        "via pdf_grammar's dynamic pdfplumber path; synthetic coverage exists "
        "(test_uk_pdf_marginal_notes.py). Production wiring is INTENTIONALLY "
        "deferred to the bulk tier-1 PDF acquisition lane (the #177 follow-up)."
    ),
    "lawvm.uk_legislation.pdf_replay_base": (
        "UK PDF (#177) PDF-derived replay-base admission — re-shapes a segmented "
        "PDF body into an IRStatute for replay. Synthetic coverage exists "
        "(test_uk_pdf_marginal_notes.py); production wiring is INTENTIONALLY "
        "deferred to the bulk tier-1 PDF acquisition lane (the #177 follow-up)."
    ),
    "lawvm.tools.uk_operation_account_residual_portfolio": (
        "UK-R1 read-only residual-owner portfolio over the canonical operation "
        "account; exercised by the UK account tests and intentionally not "
        "production-imported because it must remain an audit projection. "
        "Banked artifact: the post-environment implementation plan; stop if a "
        "consumer would resolve effects, lower operations, or grant replay "
        "authority. Delete or replace it when the canonical UK account exposes "
        "the same owner partition directly."
    ),
    "lawvm.tools.fi_creation_witness_census": (
        "FI-C0 read-only creation-witness census over the existing apply-occurrence "
        "sink; exercised by real replay and synthetic occupancy tests, but "
        "intentionally not production-imported until a real eligible INSERT and "
        "apply-owner review clear FI-C1. It must never authorize replay or mint "
        "identity; delete or replace it when the canonical observation owner "
        "emits the same complete population."
    ),
    # #186 load-bearing follow-up: sweden/norway/finland ``totalization_table`` are
    # no longer here — the grafters now statically import them and dispatch on
    # ``table.lookup(...)`` at their off-domain sites, so the tables (and the
    # neutral ``core.totalization`` type they build on) are LIVE, reachable from
    # the production apply paths. FINLAND (#206 tail): ``restructure_plan.py`` and
    # ``apply_typed_dispatch.py`` now read
    # ``FI_TOTALIZATION_TABLE.lookup(action, failure).code`` at the RENUMBER
    # self-relabel / dest-occupied and the REPEAL parent-absent sites (θ is the
    # single source of those three codes, byte-identical). FI's occupancy-
    # observation cells stay declared (routing N-A — not a single-cell partition),
    # but the module now has a production importer, so it is LIVE and its allowlist
    # entry was removed (a legitimate one-way ratchet shrink: frontier wired to
    # production, mirroring the SE/NO/label_algebra flips).
    # #186 load-bearing follow-up (#206 tail): ``finland.label_algebra`` is no
    # longer here — ``finland/merge.py`` now statically imports ``fi_label_sort_key``
    # and dispatches the container-section sibling-merge ORDERING through it (the
    # ``FI_LABEL_ALGEBRA.order`` operation), so the algebra is LIVE, reachable from
    # the production merge path — the FI analogue of EE routing its sibling-merge
    # sorts through ``ee_label_sort_key``. The allowlist entry + the
    # ``replay_exercised: false`` baseline row were flipped (a legitimate one-way
    # ratchet shrink: frontier wired to production). The generic ``insert_sorted``
    # reroute and the fresh-letter ``successor_set`` mint stay direct — see the
    # module docstring for why FI (built on ``_section_sort_key``, not the core
    # ``default_label_sort_key``) cannot re-route them byte-identically.
    # #186 load-bearing follow-up: ``uk_legislation.label_algebra`` is no longer here
    # — ``uk_legislation/replay_insert_apply.py`` (module-level) and
    # ``apply_rebuild.py`` now import ``uk_label_sort_key`` and route the grafter's
    # sibling insertion-position sorts (``uk_resolve_insertion_parent`` /
    # ``uk_find_body_predecessor_parent`` / ``uk_insert_into_children``) through it
    # (the ``UK_LABEL_ALGEBRA.order`` operation), so the algebra is LIVE, reachable
    # from the production replay/apply path — the UK analogue of EE routing its
    # sibling sorts through ``ee_label_sort_key`` and FI through ``fi_label_sort_key``.
    # Byte-identical BY CONSTRUCTION (``uk_label_sort_key`` returns
    # ``UK_LABEL_ALGEBRA.parse(label).sort_key``, which is
    # ``ordering._label_sort_key(label)``). The allowlist entry was removed (a
    # legitimate one-way ratchet shrink: frontier wired to production).
    # ``replay_exercised`` is Finland-only, so no baseline replay-map row changes for
    # UK. Unlike US (a span-materializer whose only sort uses the shared
    # ``default_label_sort_key``, terminally declared-only), UK IS a tree grafter with
    # a ``_label_sort_key``-keyed sort, so a byte-safe routing site exists.
    "lawvm.us_federal.label_algebra": (
        "#186 §4.2 item 4 LabelAlgebra extended to U.S. federal as a DECLARED spec. "
        "US_LABEL_ALGEBRA mirrors the U.S. Code numeric-stem + ``106A`` letter-insert "
        "section-label calculus (parse / order / successor / collision) built from "
        "the SHARED kernel primitives the US frontend orders on "
        "(core.tree_ops.default_label_sort_key / normalized_label_key); the "
        "successor is synthesized from that decomposition (US has NO standalone "
        "next-section-label helper — an honest gap, structurally the letter "
        "transpose of EE's synthesized ``stem_(max+1)`` superscript successor). It "
        "is conformance-tested (test_label_algebra_us.py binds each op to that real "
        "code) but, parallel-first per #186, has no production importer yet — like "
        "FI, US's grafter still positions inserts via the shared "
        "default_label_sort_key. Routing the grafter through it is the load-bearing "
        "follow-up (the EE shape), deferred here."
    ),
    "lawvm.tools.fi_he_equivalence_masking": (
        "P3.2 measurement harness: the nearest-wrong material-mutant battery that "
        "MEASURES the shared-parser HE op equivalence's false-accept (masking) rate "
        "(currently 0/N on the pinned battery). Exercised hermetically by "
        "test_fi_he_equivalence_masking (a ratchet asserting zero material masking) — "
        "a measurement tool by design, not a production-pipeline importer. The module-"
        "role scanner graphs only src/ imports, so a test-only harness classifies dead; "
        "kept here (like the vision-eval / temporal-holdout validation harnesses) rather "
        "than wired into production, which would run the mutant battery on every read."
    ),
    "lawvm.tools.a6_private_bundle_preflight": (
        "RC2 private A6 evidence-bundle preflight: reference-closed, non-authorizing "
        "candidate/refusal validation exercised by the real FI ordinary-operation "
        "account suite; production/publication wiring is intentionally deferred "
        "until the clean-publication owner and ALG-CHECK1 admission contract are "
        "ratified."
    ),
    "lawvm.core.assurance_case_composition": (
        "Internal consolidation/currentness assurance-case composition pilot; "
        "exercised by tests/test_assurance_case_composition.py. Deliberately "
        "unwired to production: evidence-only premise-graph/defeater calculus "
        "with no public schema and no mutation/replay authority until a "
        "maintained claim-composition consumer binds it."
    ),
}

@dataclass(frozen=True, slots=True)
class FrontierOwnership:
    """Time-bounded ownership for an intentionally non-production module.

    A frontier row is an accounting record, not replay authority.  It names
    the stop condition, the evidence already banked, the parity/replacement
    seam, and the deletion trigger so a test-support lane cannot become an
    unowned permanent exception.
    """

    module: str
    classification: Literal["dead", "test_only_live"]
    owner: str
    expires_on: date
    stop_condition: str
    banked_artifact: str
    parity_or_replacement: str
    deletion_trigger: str


_POLAND_FRONTIER_SUBMODULES: tuple[str, ...] = (
        "lawvm.poland.acquisition",
        "lawvm.poland.acquisition_types",
        "lawvm.poland.amendatory",
        "lawvm.poland.amendment_ast",
        "lawvm.poland.amendment_census",
        "lawvm.poland.amendment_parser",
        "lawvm.poland.archive_pilot",
        "lawvm.poland.census",
        "lawvm.poland.certificates",
        "lawvm.poland.checkpoint_acquisition",
        "lawvm.poland.checkpoints",
        "lawvm.poland.commencement",
        "lawvm.poland.compare",
        "lawvm.poland.constitutional_effects",
        "lawvm.poland.constitutional_lowering",
        "lawvm.poland.corrections",
        "lawvm.poland.drafting_rules",
        "lawvm.poland.dry_run",
        "lawvm.poland.eli_api",
        "lawvm.poland.eu_relations",
        "lawvm.poland.findings",
        "lawvm.poland.history",
        "lawvm.poland.html_struct",
        "lawvm.poland.identifiers",
        "lawvm.poland.inventory",
        "lawvm.poland.payloads",
        "lawvm.poland.pipeline",
        "lawvm.poland.relation_completeness",
        "lawvm.poland.relations",
        "lawvm.poland.replay",
        "lawvm.poland.savings",
        "lawvm.poland.source_account_rebuild",
        "lawvm.poland.source_accounts",
        "lawvm.poland.source_manifestations",
        "lawvm.poland.source_stack",
        "lawvm.poland.source_stack_acquisition",
        "lawvm.poland.sources",
        "lawvm.poland.starter",
        "lawvm.poland.storage",
        "lawvm.poland.structural_source",
        "lawvm.poland.target_resolution",
        "lawvm.poland.temporal_effects",
        "lawvm.poland.temporal_evidence",
        "lawvm.poland.temporal_lowering",
        "lawvm.poland.work_graph",
)


def _poland_frontier_rows() -> tuple[FrontierOwnership, ...]:
    """Account for every observation-only Poland module explicitly.

    The role scanner reports package descendants independently. Keep one
    shared, time-bounded ownership contract for that deliberately unserved
    frontend without collapsing those module-level accounting rows into a
    prefix exception.
    """

    _DEAD_POLAND_FRONTIER = frozenset(
        {
            "lawvm.poland.checkpoint_acquisition",
            "lawvm.poland.source_stack_acquisition",
        }
    )
    return tuple(
        FrontierOwnership(
            module=module,
            classification=(
                "dead" if module in _DEAD_POLAND_FRONTIER else "test_only_live"
            ),
            owner="poland/frontend-integration",
            expires_on=date(2026, 9, 30),
            stop_condition=(
                "Stop widening the Poland acquisition/replay surface until one "
                "canonical production entrypoint and checkpoint consumer own "
                "the frontend."
            ),
            banked_artifact="notes/POLAND_IMPLEMENTATION_PLAN.md",
            parity_or_replacement=(
                "The Poland package is an observation-only acquisition/replay "
                "frontier; its source accounts, temporal claims, and residuals "
                "remain typed and cannot authorize a cross-jurisdiction replay "
                "path."
            ),
            deletion_trigger=(
                "Delete unused Poland modules or wire the package through a "
                "maintained Poland CLI/checkpoint consumer after saved-corpus "
                "parity is proven."
            ),
        )
        for module in _POLAND_FRONTIER_SUBMODULES
    )


FRONTIER_OWNERSHIP: tuple[FrontierOwnership, ...] = (
    FrontierOwnership(
        module="lawvm.core.distribution_manifest",
        classification="dead",
        owner="core/distribution-release",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending distribution-manifest fields until a production pack "
            "or reliance publication consumer binds DistributionManifest."
        ),
        banked_artifact="tests/test_distribution_release_gates.py",
        parity_or_replacement=(
            "Typed licensing/privacy/provenance/external-service/publication-scope "
            "account for distributability; permanently non-authorizing."
        ),
        deletion_trigger=(
            "Wire into a maintained pack/reliance publication consumer and shrink "
            "this frontier row, or delete if a different canonical distribution "
            "owner replaces it with parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.required_semantic_gates",
        classification="dead",
        owner="core/distribution-release",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop adding mandatory-gate inventory rows unless a CI/release owner "
            "file will keep the exact needles live."
        ),
        banked_artifact="tests/test_distribution_release_gates.py",
        parity_or_replacement=(
            "Closed needle inventory so mandatory semantic gates cannot be "
            "deleted while repository checks remain green; host branch "
            "protection stays external."
        ),
        deletion_trigger=(
            "Retire when a different canonical gate-protection owner replaces "
            "this inventory with parity, or when a live production importer "
            "binds the inventory."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.public_reliance",
        classification="test_only_live",
        owner="core/public-reliance",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the public reliance certificate until a production "
            "publication/compile consumer binds mint_public_reliance_certificate "
            "and the reliance query surfaces."
        ),
        banked_artifact="tests/substrate/test_public_reliance.py",
        parity_or_replacement=(
            "Public reliance identity binds assumption root, machine expiry "
            "assessments, policy, external checker identity/result, source "
            "currentness, and lifecycle head without minting mutation authority."
        ),
        deletion_trigger=(
            "Wire into a maintained reliance publication consumer and shrink this "
            "frontier row, or delete if a different canonical reliance owner "
            "replaces it with parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.public_reliance.assumption_expiry",
        classification="test_only_live",
        owner="core/public-reliance",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop adding expiry predicate kinds until a production consumer "
            "evaluates AssumptionWorldSnapshot at reliance mint time."
        ),
        banked_artifact="tests/substrate/test_public_reliance.py",
        parity_or_replacement=(
            "Typed expiry predicates assess AssumptionRegister entries on the "
            "reliance plane without perturbing semantic object hashes."
        ),
        deletion_trigger=(
            "Retire with the package frontier when production reliance minting "
            "consumes these assessments."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.public_reliance.certificate",
        classification="test_only_live",
        owner="core/public-reliance",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop minting additional certificate fields until a production "
            "consumer binds the closed identity tuple."
        ),
        banked_artifact="tests/substrate/test_public_reliance.py",
        parity_or_replacement=(
            "Reliance certificate carriers keep authorizes_mutation permanently "
            "false and separate reliance identity from semantic output roots."
        ),
        deletion_trigger=(
            "Retire with the package frontier when production publication "
            "consumes PublicRelianceCertificate."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.public_reliance.queries",
        classification="test_only_live",
        owner="core/public-reliance",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending reliance lifecycle queries until a production "
            "consumer owns current/stale/historical/withdrawn projections."
        ),
        banked_artifact="tests/substrate/test_public_reliance.py",
        parity_or_replacement=(
            "Reliance-certificate lifecycle queries only; not the D3 "
            "artifact-family lifecycle store."
        ),
        deletion_trigger=(
            "Retire with the package frontier when a production reliance query "
            "entrypoint consumes PublicRelianceLedger."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.legal_state_commit",
        classification="test_only_live",
        owner="core/legal-state-commit",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the CAS/history owner until an apply/admission consumer "
            "binds LegalStateCommitStore for reservation and commit."
        ),
        banked_artifact="tests/substrate/test_legal_state_commit.py",
        parity_or_replacement=(
            "Exact-head/generation CAS, durable bundle publication, typed stale-head, "
            "and complete old-or-new recovery are owned here; AF2 authority_verifier "
            "remains model-only and must not grow a second commit path."
        ),
        deletion_trigger=(
            "Wire into the ratified apply/admission sink and shrink this frontier row, "
            "or delete if a different canonical commit owner replaces it with parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.legal_state_commit.account",
        classification="test_only_live",
        owner="core/legal-state-commit",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending account reconstruction until the commit store is bound "
            "by a production apply/admission consumer."
        ),
        banked_artifact="tests/substrate/test_legal_state_commit.py",
        parity_or_replacement=(
            "Closed category roots reconstruct the operational transition account; "
            "the promotion-chain draft and AF2 model account remain non-authorizing."
        ),
        deletion_trigger=(
            "Retire with the package frontier when a production consumer owns the "
            "same closed account reconstruction."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.legal_state_commit.carriers",
        classification="test_only_live",
        owner="core/legal-state-commit",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop minting additional commit carriers until production admission "
            "binds the existing closed outcome vocabulary."
        ),
        banked_artifact="tests/substrate/test_legal_state_commit.py",
        parity_or_replacement=(
            "Typed binding/account/bundle/stale-head carriers with "
            "authorizes_mutation permanently false."
        ),
        deletion_trigger=(
            "Retire with the package frontier when the production commit path "
            "consumes these carriers or replaces them with an equivalent owner."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.legal_state_commit.store",
        classification="test_only_live",
        owner="core/legal-state-commit",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the store API until apply/admission binds "
            "commit_transition and recover_namespace."
        ),
        banked_artifact="tests/substrate/test_legal_state_commit.py",
        parity_or_replacement=(
            "SemanticStreamStore provides opaque CAS durability; this module owns "
            "legal-state meaning, history disposition, and recovery completeness."
        ),
        deletion_trigger=(
            "Retire the frontier row when a production entrypoint imports and uses "
            "LegalStateCommitStore as the sole namespace commit path."
        ),
    ),
    FrontierOwnership(
        module="lawvm.substrate.trace_checker",
        classification="test_only_live",
        owner="substrate/certified-trace-checker",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the L3 trace checker until a maintained certificate "
            "bundle consumer owns checked admission over committed roots."
        ),
        banked_artifact="tests/substrate/test_trace_checker.py",
        parity_or_replacement=(
            "The checker folds declared patches over an explicitly supplied covering "
            "state and never parses legal prose, lowers operations, or calls replay."
        ),
        deletion_trigger=(
            "Delete or wire after a production certificate-verification consumer "
            "preserves root, checkpoint, and residual parity without a second kernel."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.result_containment",
        classification="dead",
        owner="result-containment/rc1",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the provisional waist until RC2 names a real clean/publication "
            "consumer and ALG-CHECK1/ALG-PACK1 own checked admission."
        ),
        banked_artifact="tests/test_cnf_replay_dossier.py",
        parity_or_replacement=(
            "The carrier is an evidence-only nominal boundary over existing replay roots; "
            "RC2 consumer refusal and the future checked carrier must preserve blocker, "
            "state, and receipt parity."
        ),
        deletion_trigger=(
            "Delete the isolated waist if RC2/ALG-CHECK1 replaces it with one established "
            "result envelope; otherwise wire the same module into the named consumer "
            "without adding a second compiler."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.a6_private_bundle_preflight",
        classification="dead",
        owner="complexity-reduction/fi-rc2-private-bundle",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the private bundle waist until RC2 names a clean-publication "
            "consumer and ALG-CHECK1 owns checked admission."
        ),
        banked_artifact="tests/test_fi_ordinary_operation_account.py",
        parity_or_replacement=(
            "The preflight consumes real replay and A6 roots as evidence only; its "
            "candidate and refusal carriers remain non-authorizing and retain receipt, "
            "nonclaim, and reference-closure parity."
        ),
        deletion_trigger=(
            "Delete the isolated preflight if RC2/ALG-CHECK1 replaces it with one "
            "established clean-publication admission owner; otherwise wire it only "
            "through the named private consumer without granting replay authority."
        ),
    ),
    FrontierOwnership(
        module="lawvm.estonia.source_consumer_census",
        classification="dead",
        owner="estonia/source-consumer-frontier",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop the source-consumer migration while no maintained consumer binds "
            "an exact coordinate, revision, work, source use, and account head."
        ),
        banked_artifact="tests/test_ee_source_consumer_census.py",
        parity_or_replacement=(
            "The census is an evidence-plane stop report over the inspected Estonia "
            "and Norway symbols; it preserves exact-subject facts, state/control-flow "
            "observations, and the no-authority finding without entering replay."
        ),
        deletion_trigger=(
            "Delete the census only when a maintained source-consumer owner records "
            "the same fact population and checked replacement parity, or wire this "
            "module through that owner without granting it mutation authority."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.authority_verifier",
        classification="test_only_live",
        owner="complexity-reduction/core-authority-verifier",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending the AF shadow comparator until a canonical authority/finality consumer is selected.",
        banked_artifact="tests/test_authority_verifier_foundation.py",
        parity_or_replacement="The verifier is an observation-only comparator and never grants an execution permit.",
        deletion_trigger="Delete or wire the verifier after the canonical authority account preserves all verdict and residual rows.",
    ),
    FrontierOwnership(
        module="lawvm.core.claim_surface_manifest",
        classification="test_only_live",
        owner="complexity-reduction/core-claim-surface",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding public-claim surface fields until the canonical publication consumer is fixed.",
        banked_artifact="tests/test_public_claim_surface.py",
        parity_or_replacement="The manifest describes public claims as evidence/projection data and cannot mutate legal state.",
        deletion_trigger="Delete or wire the manifest after a canonical publication owner preserves claim identity and coverage parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.cnf_checker",
        classification="test_only_live",
        owner="complexity-reduction/core-cnf-checker",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening expected-universe checks until the canonical CNF projection consumer is selected.",
        banked_artifact="tests/test_cnf_checker.py",
        parity_or_replacement="The checker compares projection rows as evidence and cannot authorize a replay operation.",
        deletion_trigger="Delete or wire after the canonical CNF verifier preserves expected-universe and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.coverage_totality",
        classification="test_only_live",
        owner="complexity-reduction/core-coverage-totality",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending coverage-unit taxonomy until the canonical coverage report consumer is selected.",
        banked_artifact="tests/test_coverage_totality_audit.py",
        parity_or_replacement="The carrier partitions coverage evidence and never turns an uncovered unit into legal state.",
        deletion_trigger="Delete or wire after the canonical coverage account preserves partition and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.ctsf_admission_gate",
        classification="test_only_live",
        owner="complexity-reduction/core-ctsf-admission",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding admission dimensions until the CTSF gate has one maintained report consumer.",
        banked_artifact="tests/test_ctsf.py",
        parity_or_replacement="The gate validates control-pair evidence and does not authorize statute replay.",
        deletion_trigger="Delete or wire after the canonical CTSF runner preserves admission, unavailable, and residual outcomes.",
    ),
    FrontierOwnership(
        module="lawvm.core.ctsf_rules",
        classification="test_only_live",
        owner="complexity-reduction/core-ctsf-rules",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding editorial rule rows until the CTSF registry consumer and version are ratified.",
        banked_artifact="tests/test_ctsf.py",
        parity_or_replacement="The rule catalog is a comparison input; it cannot silently rewrite source or legal state.",
        deletion_trigger="Delete or wire after a canonical CTSF rule registry preserves rule identity and classification parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.fire_drill_registry",
        classification="test_only_live",
        owner="complexity-reduction/core-fire-drill-registry",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding drill classifications until the production guard registry owns the remaining drills.",
        banked_artifact="tests/test_fi_guard_liveness.py",
        parity_or_replacement="The registry classifies guard-liveness evidence and does not apply or authorize operations.",
        deletion_trigger="Delete or migrate after a canonical guard registry preserves every blocking-rule drill and witness.",
    ),
    FrontierOwnership(
        module="lawvm.core.invariant_spec",
        classification="test_only_live",
        owner="complexity-reduction/core-invariant-spec",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding invariant buckets until the canonical invariant declaration owner is selected.",
        banked_artifact="tests/test_invariant_generator.py",
        parity_or_replacement="Machine-readable invariant rows are evidence declarations and cannot grant replay authority.",
        deletion_trigger="Delete or wire after the canonical invariant owner preserves ids, buckets, and liveness parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.proof_surfaces",
        classification="test_only_live",
        owner="complexity-reduction/core-proof-surfaces",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding proof-surface projections until the canonical evidence consumer is selected.",
        banked_artifact="tests/test_fi_proof_surfaces.py",
        parity_or_replacement="The read model projects owned proof facts without collapsing planes or authorizing replay.",
        deletion_trigger="Delete or wire after a canonical proof-surface owner preserves row and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.public_claim_evaluation",
        classification="test_only_live",
        owner="complexity-reduction/core-public-claim-evaluation",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending claim-evaluation verdicts until the publication consumer and schema are fixed.",
        banked_artifact="tests/test_public_claim_evaluation.py",
        parity_or_replacement="Evaluation rows are non-granting assessments over declared claims and evidence.",
        deletion_trigger="Delete or wire after the canonical public-claim evaluator preserves verdict and finding parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.public_claim_lifecycle",
        classification="test_only_live",
        owner="complexity-reduction/core-public-claim-lifecycle",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding lifecycle transitions until the append-only publication consumer is selected.",
        banked_artifact="tests/test_public_claim_lifecycle.py",
        parity_or_replacement="The lifecycle is an evidence/projection history and cannot mutate legal-state timelines.",
        deletion_trigger="Delete or wire after the canonical claim lifecycle preserves append-only transition parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.artifact_lifecycle",
        classification="test_only_live",
        owner="complexity-reduction/core-artifact-lifecycle",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding shared lifecycle protocol surfaces until family owners and current-head consumers are selected.",
        banked_artifact="tests/test_artifact_lifecycle.py",
        parity_or_replacement="Shared append-only event/account protocol only; no universal ArtifactStatus and no replay authority.",
        deletion_trigger="Delete or wire after reliance-bearing family owners preserve current-head query parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.artifact_lifecycle.protocol",
        classification="test_only_live",
        owner="complexity-reduction/core-artifact-lifecycle",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening protocol event kinds until each family owner binds them without a universal status enum.",
        banked_artifact="tests/test_artifact_lifecycle.py",
        parity_or_replacement="Protocol carriers distinguish historical reconstruction from store-backed currentness.",
        deletion_trigger="Delete or fold into the package root once family owners stabilize.",
    ),
    FrontierOwnership(
        module="lawvm.core.artifact_lifecycle.store",
        classification="test_only_live",
        owner="complexity-reduction/core-artifact-lifecycle",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding store backends until the durable lifecycle publication consumer is selected.",
        banked_artifact="tests/test_artifact_lifecycle.py",
        parity_or_replacement="In-memory append-only store owns current-head commitments; replay retains root mismatches.",
        deletion_trigger="Delete or replace after a durable store preserves account and head parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.artifact_lifecycle.stage_artifact",
        classification="test_only_live",
        owner="complexity-reduction/core-stage-artifact-lifecycle",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening stage-artifact lifecycle transitions until the stage-reuse consumer binds current heads.",
        banked_artifact="tests/test_artifact_lifecycle.py",
        parity_or_replacement="Narrow stage-artifact family owner over the shared protocol; never authorizes cache serve or replay.",
        deletion_trigger="Delete or wire after stage-reuse/admission preserves lifecycle-head parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.durable_op_failure",
        classification="test_only_live",
        owner="complexity-reduction/core-durable-op-failure",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding shared failure-account surfaces until a second production waist binds the interface.",
        banked_artifact="tests/test_durable_op_failure_and_resource_budget.py",
        parity_or_replacement="Shared attempt/idempotency/disposition/retry/recovery account only; no universal OperationStatus and no replay authority.",
        deletion_trigger="Delete or wire after two real side-effecting owners preserve idempotent retry parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.durable_op_failure.protocol",
        classification="test_only_live",
        owner="complexity-reduction/core-durable-op-failure",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening residual vocabulary until each waist owner binds dispositions without a global status enum.",
        banked_artifact="tests/test_durable_op_failure_and_resource_budget.py",
        parity_or_replacement="Protocol carriers distinguish completed, idempotent replay, blocked, and UNKNOWN side effects.",
        deletion_trigger="Delete or fold into the package root once waist owners stabilize.",
    ),
    FrontierOwnership(
        module="lawvm.core.durable_op_failure.stage_durable_write",
        classification="test_only_live",
        owner="complexity-reduction/core-stage-durable-write",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening stage-durable-write transitions until the stage publication consumer binds failure accounts.",
        banked_artifact="tests/test_durable_op_failure_and_resource_budget.py",
        parity_or_replacement="Narrow stage durable-write owner over the shared failure-account interface; no replay authority.",
        deletion_trigger="Delete or wire after stage publication preserves idempotent retry parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.resource_budget",
        classification="test_only_live",
        owner="complexity-reduction/core-resource-budget",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding cumulative budget dimensions until an acquisition ingress consumer owns IngressAccount.",
        banked_artifact="tests/test_durable_op_failure_and_resource_budget.py",
        parity_or_replacement="Cumulative ResourceBudget + IngressAccount; per-member declared-size stays in archive_safety.",
        deletion_trigger="Delete or wire after at least one acquisition lane retains accepted and rejected members under the account.",
    ),
    FrontierOwnership(
        module="lawvm.core.resource_budget.protocol",
        classification="test_only_live",
        owner="complexity-reduction/core-resource-budget",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening budget dimensions until ingress consumers bind exhaustion residuals.",
        banked_artifact="tests/test_durable_op_failure_and_resource_budget.py",
        parity_or_replacement="Exhaustion terminates as typed blocked/partial accounts; never silent success or absence.",
        deletion_trigger="Delete or fold into the package root once ingress owners stabilize.",
    ),
    FrontierOwnership(
        module="lawvm.eu.eu_acquire_closure",
        classification="test_only_live",
        owner="complexity-reduction/eu-acquisition-closure",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening EU DAG acquisition until the maintained cellar/report consumer is selected.",
        banked_artifact="tests/test_eu_acquire_closure.py",
        parity_or_replacement="The closure walker emits acquisition evidence and typed gaps; it never treats missing acts as acquired.",
        deletion_trigger="Delete or wire after a canonical EU acquisition owner preserves manifest, gap, and source-hash parity.",
    ),
    FrontierOwnership(
        module="lawvm.eu.eu_enumerate",
        classification="test_only_live",
        owner="complexity-reduction/eu-acquisition-enumeration",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding EU enumeration sources until one versioned acquisition catalog is maintained.",
        banked_artifact="tests/eu/test_eu_enumerate.py",
        parity_or_replacement="Enumeration results are source/evidence inputs with explicit unavailable rows, not replay operations.",
        deletion_trigger="Delete or wire after the canonical EU catalog preserves enumeration and gap classification parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.fi_fi_dossiers",
        classification="test_only_live",
        owner="complexity-reduction/fi-fi-evidence",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding divergence-worklist fields until the saved FI-FI report consumer is selected.",
        banked_artifact="tests/test_fi_fi_dossier_totality.py",
        parity_or_replacement="Dossier rows project first-divergence evidence and cannot authorize a legal mutation.",
        deletion_trigger="Delete or wire after a canonical FI-FI dossier owner preserves worklist and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.johtolause.census_adjudication",
        classification="test_only_live",
        owner="complexity-reduction/fi-johtolause-census",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding adjudication predicates until the saved johtolause census report is maintained.",
        banked_artifact="tests/test_fi_census_adjudication.py",
        parity_or_replacement="Adjudication predicates classify evidence rows and cannot select or mutate legal state.",
        deletion_trigger="Delete or wire after a canonical census owner preserves predicate, gap, and row parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.johtolause.fallback_residue",
        classification="test_only_live",
        owner="complexity-reduction/fi-johtolause-census",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding fallback-residue categories until the johtolause parser owns the remaining residual family.",
        banked_artifact="tests/test_fi_fallback_residue_registry.py",
        parity_or_replacement="The closed registry records unsupported surface residue and cannot authorize a guessed operation.",
        deletion_trigger="Delete or wire after the canonical parser preserves residue identity and strict-disposition parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.johtolause.token_model",
        classification="test_only_live",
        owner="complexity-reduction/fi-johtolause-token-model",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding token-model fields until the canonical johtolause parser waist is selected.",
        banked_artifact="tests/test_fi_token_model.py",
        parity_or_replacement="Token tapes and views are surface syntax carriers and cannot authorize replay directly.",
        deletion_trigger="Delete or wire after the canonical parser preserves token identity, annotations, and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.legal_surface.family_census",
        classification="test_only_live",
        owner="complexity-reduction/fi-legal-surface-census",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding family-census projections until the canonical SourceSyntaxGraph consumer is selected.",
        banked_artifact="tests/test_fi_family_census.py",
        parity_or_replacement="The differential census reports syntax-family evidence and cannot lower or authorize operations.",
        deletion_trigger="Delete or wire after the canonical family census preserves population and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.references.annotation_independence_census",
        classification="test_only_live",
        owner="complexity-reduction/fi-reference-census",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding annotation-dependence fields until the canonical reference reliability consumer is selected.",
        banked_artifact="tests/test_fi_annotation_independence.py",
        parity_or_replacement="The census measures evidence dependence and cannot promote annotations to replay authority.",
        deletion_trigger="Delete or wire after a canonical reference census preserves family, independence, and residue parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.references.annotation_witness_census",
        classification="test_only_live",
        owner="complexity-reduction/fi-reference-census",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding annotation-reliability fields until the canonical reference witness consumer is selected.",
        banked_artifact="tests/test_fi_annotation_reliability.py",
        parity_or_replacement="The census reports annotation-vs-grammar evidence and cannot authorize a target.",
        deletion_trigger="Delete or wire after a canonical reference census preserves witness, family, and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.performance_dossier",
        classification="dead",
        owner="complexity-reduction/performance-evidence",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending the detached parity dossier until a canonical performance consumer is named.",
        banked_artifact="tests/test_performance_dossier.py",
        parity_or_replacement="The dossier remains an observation-only parity carrier; the canonical output account owns replay semantics.",
        deletion_trigger="Delete the carrier and its tests when the canonical performance consumer replaces this detached comparison seam.",
    ),
    FrontierOwnership(
        module="lawvm.core.proof_transaction",
        classification="dead",
        owner="complexity-reduction/proof-transaction-shadow",
        expires_on=date(2026, 9, 30),
        stop_condition="Keep the copy-on-write proof workspace shadow-only until independent transition accounting and CO-R1/CO-R2 operation ownership are ratified.",
        banked_artifact="tests/test_proof_transaction.py",
        parity_or_replacement="The workspace checks one typed tree edit and its mutation boundary; it never becomes a replay kernel or grants execution authority.",
        deletion_trigger="Delete or wire only after the canonical apply owner supplies complete operation, receipt, and independent transition-account parity.",
    ),
    FrontierOwnership(
        module="lawvm.core.transition_artifact_compare",
        classification="dead",
        owner="complexity-reduction/transition-artifact-shadow",
        expires_on=date(2026, 9, 30),
        stop_condition="Keep transition-artifact comparison observation-only until the six-algebra transition account has an independent producer and verifier.",
        banked_artifact="tests/test_transition_artifact_compare.py",
        parity_or_replacement="The comparator checks typed artifact projections and residuals without selecting or mutating legal state.",
        deletion_trigger="Delete or wire only after a canonical transition account preserves operation population, receipt crosswalk, and state-root parity.",
    ),
    FrontierOwnership(
        module="lawvm.finland.cited_scope_stage",
        classification="dead",
        owner="complexity-reduction/fi-cited-scope-stage-shadow",
        expires_on=date(2026, 9, 30),
        stop_condition="Keep the cited-scope stage adapter as an observation-only seam until FI operation ownership, receipt accounting, and exact-subject admission are independently proven.",
        banked_artifact="tests/test_fi_cited_scope_stage.py",
        parity_or_replacement="The adapter validates stage-shaped cited-scope evidence and cache keys; it is not wired to replay and cannot authorize a mutation.",
        deletion_trigger="Delete or wire only after the canonical FI compiler owns the same roots, receipts, and refusal residuals with no parallel replay path.",
    ),
    FrontierOwnership(
        module="lawvm.finland.source_coordinate_provenance",
        classification=cast(Any, "live"),
        owner="finland/source-coordinate-evidence",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Keep the selected-clause coordinate seam detached until a maintained "
            "source-expression consumer and exact qualification owner are named."
        ),
        banked_artifact=(
            "tests/test_fi_source_coordinate_provenance.py"
        ),
        parity_or_replacement=(
            "The seam joins acquisition-selected XML coordinates to parser-owned "
            "evidence only; it cannot lower an operation, select a target, or "
            "authorize replay."
        ),
        deletion_trigger=(
            "Delete or replace the detached seam when a maintained source-expression "
            "owner preserves its structural, byte-span, residual, and non-authorizing "
            "evidence without a second recognizer."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.fi_pipeline_gold_batch",
        classification="dead",
        owner="complexity-reduction/fi-batch-accounting",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the observation-only runner until a saved capture/source "
            "population exists for exact predecessor parity."
        ),
        banked_artifact="notes/ACCIDENTAL_COMPLEXITY_E3_FI_BATCH_ACCOUNTING_2026-08-11.md",
        parity_or_replacement=(
            "Run the batch runner and the historical FI gold predecessor on the same "
            "saved population and compare exact case ids, check rows, and outcome classes."
        ),
        deletion_trigger=(
            "Delete the runner and its tests, or wire it to the canonical verification "
            "consumer, after saved-run parity and before expiry; never promote it merely "
            "to satisfy import reach."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.audit_channels",
        classification="dead",
        owner="complexity-reduction/fi-audit-channels",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening corpus audit channels until a canonical report consumer is named.",
        banked_artifact="tests/test_fi_audit_channels.py",
        parity_or_replacement="The channel runner remains an evidence-plane adapter over the typed corpus sweep and audit owners.",
        deletion_trigger="Delete or wire the runner to a maintained report consumer after a saved bounded audit population proves replacement parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.cmd_migrate_manual_claims",
        classification="dead",
        owner="complexity-reduction/manual-claims-migration",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding v2.2 migration fields until the legacy manual-claims population and v3 graph consumer are settled.",
        banked_artifact="tests/test_fi_cmd_migrate_manual_claims.py",
        parity_or_replacement="The one-shot migration preserves v2.2 hashes and idempotent v3 graph objects; it never grants replay authority.",
        deletion_trigger="Delete only after the legacy manual-claims population is archived and a checked graph migration successor owns every stored artifact.",
    ),
    FrontierOwnership(
        module="lawvm.tools.coverage_totality_report",
        classification="dead",
        owner="complexity-reduction/coverage-totality",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending the offline coverage survey until the core coverage-totality assertion has a canonical report consumer.",
        banked_artifact="tests/test_coverage_totality_audit.py",
        parity_or_replacement="The report is an observation-only adapter over core coverage carriers; it does not replace the core assertion.",
        deletion_trigger="Delete the report only with the detached core survey contract after a successor preserves partition and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.fi_document_invariant_audit",
        classification="dead",
        owner="complexity-reduction/fi-document-invariants",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding document-audit output fields until the API/report consumer is selected.",
        banked_artifact="tests/test_fi_document_invariants.py",
        parity_or_replacement="The bounded runner streams typed document findings and never chooses a language or repairs legal state.",
        deletion_trigger="Delete or wire the runner after a saved bilingual source population proves exact report parity at the API boundary.",
    ),
    FrontierOwnership(
        module="lawvm.tools.fi_scope_confidence_gap_census",
        classification="dead",
        owner="complexity-reduction/fi-scope-gap-census",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop treating the census as a complete population until attempted/succeeded/failed partitions are sourced from a saved corpus.",
        banked_artifact="tests/test_fi_scope_gap_census.py",
        parity_or_replacement="The census projects typed LS-05 findings and records failed-statute partitions; it never fabricates scope or authorizes replay.",
        deletion_trigger="Delete or replace after a saved corpus account and canonical scope-gap consumer preserve row and failure parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.oracle_defect_confirmation_cli",
        classification="dead",
        owner="complexity-reduction/oracle-confirmation",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop expanding confirmation commands until an external-keeper workflow and stored inventory are maintained.",
        banked_artifact="tests/test_oracle_defect_confirmation.py",
        parity_or_replacement="The CLI writes evidence-plane keeper confirmations only; the canonical residual inventory remains authoritative.",
        deletion_trigger="Delete the CLI only after a maintained confirmation workflow replaces its store and coverage semantics.",
    ),
    FrontierOwnership(
        module="lawvm.tools.recall_audit",
        classification="dead",
        owner="complexity-reduction/fi-reference-recall",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening the proxy sweep until a saved supported reference population exists.",
        banked_artifact="tests/test_fi_recall_audit.py",
        parity_or_replacement="The gold/proxy audit remains observation-only and never promotes a surface hit to a target.",
        deletion_trigger="Delete after an independently meaningful detector-coverage property supersedes both gold and proxy witnesses.",
    ),
    FrontierOwnership(
        module="lawvm.tools.se_bench",
        classification="dead",
        owner="complexity-reduction/se-bench-adapter",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding Sweden bench mappings until a canonical comparator consumer is selected.",
        banked_artifact="tests/test_bench_contract_adapters.py",
        parity_or_replacement="The adapter preserves typed status/residue/witness mapping and never enters replay.",
        deletion_trigger="Delete after a canonical Sweden comparator preserves exact status and residual parity on a frozen population.",
    ),
    FrontierOwnership(
        module="lawvm.tools.seeded_fault_study",
        classification="dead",
        owner="complexity-reduction/seeded-fault-study",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending the seeded-fault harness until a saved real-corpus fault population exists.",
        banked_artifact="tests/test_seeded_fault_study.py",
        parity_or_replacement="The harness is an observation-only falsifier and cannot mint an operation or coverage claim.",
        deletion_trigger="Delete after a canonical independent mutation/fault property replaces the pinned synthetic rails.",
    ),
    FrontierOwnership(
        module="lawvm.tools.fi_timeline_adjudication_dossiers",
        classification="dead",
        owner="complexity-reduction/fi-gb6-timeline-dossiers",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop extending the GB6 row projection until the timeline owner and "
            "reviewer disposition store are named."
        ),
        banked_artifact="tests/test_fi_timeline_adjudication_dossiers.py",
        parity_or_replacement=(
            "The carrier preserves the committed fixture rows, roots, and "
            "review handoff fields without changing replay or timeline state."
        ),
        deletion_trigger=(
            "Delete or wire after a canonical timeline adjudication consumer "
            "preserves row, witness, and unresolved-disposition parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.stage_account_compare",
        classification="dead",
        owner="complexity-reduction/iae-02-stage-account-comparator",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop at the declared certificate-bundle account surface; do not "
            "extend the comparator into a complete StageResult or serving cache."
        ),
        banked_artifact="tests/test_iae_stage_account_compare.py",
        parity_or_replacement=(
            "The comparator validates and compares residual, finding, coverage, "
            "and stage roots while explicitly leaving value, evidence, and "
            "authority unrepresented."
        ),
        deletion_trigger=(
            "Delete or replace after an owner-routed complete account comparator "
            "preserves the declared artifact and runtime-component boundaries."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.spec_ledger_discovery",
        classification="dead",
        owner="complexity-reduction/spec-ledger-discovery",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening discovery heuristics until all catalog families share a reviewed AST surface.",
        banked_artifact="tests/test_spec_ledger_discovery.py",
        parity_or_replacement="The locator supplies evidence-plane emit-site provenance and never authorizes a rule.",
        deletion_trigger="Delete after a canonical catalog-discovery owner preserves exact uncataloged-id and location parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.spec_ledger_glue",
        classification="dead",
        owner="complexity-reduction/spec-ledger-glue",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding precedence/lens components until the versioned spec-ledger consumer is selected.",
        banked_artifact="tests/test_spec_ledger_meta.py",
        parity_or_replacement="Glue rows are versioned, falsifiable evidence and do not alter comparison or replay behavior by themselves.",
        deletion_trigger="Delete after a canonical precedence/lens registry owns all rows with version and falsifier parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.spec_ledger_nz_catalog",
        classification="dead",
        owner="complexity-reduction/spec-ledger-nz",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding NZ hypotheses outside the discovered witness surface until the adapter/catalog boundary is ratified.",
        banked_artifact="tests/test_spec_ledger_nz_catalog.py",
        parity_or_replacement="The NZ catalog is anti-drift evidence; adapter overlap remains the single authoritative prose source.",
        deletion_trigger="Delete or merge after a canonical NZ catalog preserves overlap, discovery, and falsifier parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.corpus_io",
        classification="test_only_live",
        owner="complexity-reduction/fi-corpus-io",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding corpus-source kinds until the audit scripts share a versioned source contract.",
        banked_artifact="tests/test_fi_audit_channels.py",
        parity_or_replacement="The helper resolves bounded source lists and parent ids for evidence sweeps; it never selects legal state.",
        deletion_trigger="Delete or wire through one canonical audit-source owner after exact source-kind and deduplication parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.corpus_sweep",
        classification="test_only_live",
        owner="complexity-reduction/fi-corpus-sweep",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening worker/error semantics until the audit report consumer is fixed.",
        banked_artifact="tests/test_fi_audit_channels.py",
        parity_or_replacement="The ordered sweep preserves input order and typed error receipts for evidence-plane workers only.",
        deletion_trigger="Delete or replace after a canonical bounded-sweep owner preserves order, errors, and progress semantics.",
    ),
    FrontierOwnership(
        module="lawvm.tools.fi_adjudication_audit",
        classification="test_only_live",
        owner="complexity-reduction/fi-adjudication-audit",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending adjudication row projections until a saved report schema is owned.",
        banked_artifact="tests/test_fi_audit_channels.py",
        parity_or_replacement="The worker projects typed finding-ledger rows and blocking residues without altering the compile result.",
        deletion_trigger="Delete or wire after a canonical adjudication report preserves row and failure classifications.",
    ),
    FrontierOwnership(
        module="lawvm.tools.fi_invariant_audit",
        classification="test_only_live",
        owner="complexity-reduction/fi-invariant-audit",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding detector-family classifications until the invariant report consumer is settled.",
        banked_artifact="tests/test_fi_audit_channels.py",
        parity_or_replacement="The audit classifies harvested invariant rows into evidence-plane phase/family/actionability dimensions.",
        deletion_trigger="Delete or replace after a canonical invariant report preserves classification and residual parity.",
    ),
    FrontierOwnership(
        module="lawvm.tools.oracle_defect_confirmation",
        classification="test_only_live",
        owner="complexity-reduction/oracle-confirmation",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding keeper-response vocabulary until an external confirmation workflow is maintained.",
        banked_artifact="tests/test_oracle_defect_confirmation.py",
        parity_or_replacement="The confirmation store is evidence-only telemetry over residual ids and cannot change replay or scoring.",
        deletion_trigger="Delete or replace after a maintained keeper store preserves confirmation, coverage, and dangling-reference semantics.",
    ),
    FrontierOwnership(
        module="lawvm.estonia.ee_authority_grounding",
        classification="dead",
        owner="complexity-reduction/ee-authority-grounding",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop widening the EE authority table until its source artifact and production consumer are selected.",
        banked_artifact="tests/test_ee_authority_grounding.py",
        parity_or_replacement="The table loader validates evidence-plane authority rows and never mints replay permission.",
        deletion_trigger="Delete or wire after a canonical EE authority consumer preserves schema, hash, and unavailable-row parity.",
    ),
    FrontierOwnership(
        module="lawvm.estonia.guard_liveness",
        classification="dead",
        owner="complexity-reduction/ee-guard-liveness",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding EE guard drills until the production guard registry owns the remaining frontier.",
        banked_artifact="tests/test_ee_guard_liveness.py",
        parity_or_replacement="The harness proves source-level guard coverage and does not apply or authorize a legal operation.",
        deletion_trigger="Delete or migrate after the production EE guard registry preserves every blocking-rule drill and negative witness.",
    ),
    FrontierOwnership(
        module="lawvm.estonia.replayability_frontier",
        classification="dead",
        owner="complexity-reduction/ee-replayability-frontier",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop broadening replayability buckets until a saved EE pair population and report consumer are fixed.",
        banked_artifact="tests/test_ee_replayability_frontier.py",
        parity_or_replacement="The diagnostic classifies typed EEPitResult states and retains unavailable/source errors as evidence.",
        deletion_trigger="Delete or wire after a canonical EE frontier report preserves pair ordering and typed state parity.",
    ),
    FrontierOwnership(
        module="lawvm.estonia.witness_attribution",
        classification="dead",
        owner="complexity-reduction/ee-witness-attribution",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding attribution fields until the EE report schema and saved population are owned.",
        banked_artifact="tests/test_ee_witness_attribution.py",
        parity_or_replacement="The surface attributes op witnesses from typed replay results and does not re-parse or mutate them.",
        deletion_trigger="Delete or wire after a canonical EE attribution projection preserves operation and residual witness parity.",
    ),
    FrontierOwnership(
        module="lawvm.eu.acquire_corpus",
        classification="dead",
        owner="complexity-reduction/eu-acquisition",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop expanding EU acquisition modes until a maintained cellar/report consumer and source snapshot are selected.",
        banked_artifact="tests/test_eu_acquire_corpus.py",
        parity_or_replacement="The resumable acquisition CLI emits typed gaps and failed items; it never silently treats unavailable acts as acquired.",
        deletion_trigger="Delete or wire after a canonical EU acquisition owner preserves manifest, gap, resume, and source-hash parity.",
    ),
    FrontierOwnership(
        module="lawvm.new_zealand.commencement",
        classification="dead",
        owner="complexity-reduction/nz-commencement",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop extending NZ commencement taxonomy until the chain-replay consumer is selected.",
        banked_artifact="tests/test_new_zealand_commencement.py",
        parity_or_replacement="The module classifies typed commencement evidence and leaves unresolved dates as residuals.",
        deletion_trigger="Delete or wire after a canonical NZ temporal owner preserves outcome and unresolved-cause parity.",
    ),
    FrontierOwnership(
        module="lawvm.sweden.se_assumptions",
        classification="dead",
        owner="complexity-reduction/se-assumptions",
        expires_on=date(2026, 9, 30),
        stop_condition="Stop adding Sweden assumption rows until a production source-history/bench consumer is named.",
        banked_artifact="tests/test_se_assumptions.py",
        parity_or_replacement="The assumption register is a typed evidence contract and cannot authorize a Sweden replay mutation.",
        deletion_trigger="Delete or wire after a canonical SE assumption registry preserves ids, source anchors, and status parity.",
    ),
    FrontierOwnership(
        module="lawvm.poland",
        classification="test_only_live",
        owner="poland/frontend-integration",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the Poland acquisition/replay surface until one canonical "
            "production entrypoint and checkpoint consumer own the frontend."
        ),
        banked_artifact="notes/POLAND_IMPLEMENTATION_PLAN.md",
        parity_or_replacement=(
            "The Poland package is an observation-only acquisition/replay frontier; "
            "its source accounts, temporal claims, and residuals remain typed and "
            "cannot authorize a cross-jurisdiction replay path."
        ),
        deletion_trigger=(
            "Delete unused Poland modules or wire the package through a maintained "
            "Poland CLI/checkpoint consumer after saved-corpus parity is proven."
        ),
    ),
    *_poland_frontier_rows(),
    FrontierOwnership(
        module="lawvm.us_federal.measurement",
        classification="test_only_live",
        owner="complexity-reduction/us-measurement",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop adding measurement dimensions until the U.S. comparator has a "
            "canonical report consumer."
        ),
        banked_artifact="tests/test_us_measurement.py",
        parity_or_replacement=(
            "The measurement harness reports evidence-plane classifier outcomes "
            "and never grants replay authority or rewrites U.S. legal state."
        ),
        deletion_trigger=(
            "Delete or wire the harness after a maintained U.S. measurement report "
            "preserves metric and residual parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.extract",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.ir",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.obligations",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.primitives",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.refinement_examples",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.report",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.tools.python_contract.seeded_verifiers",
        classification="test_only_live",
        owner="python-mechanisms/contract-ir",
        expires_on=date(2026, 9, 30),
        stop_condition=(
            "Stop widening the static Python-contract IR until a maintained "
            "verifier consumer owns checked obligation reports."
        ),
        banked_artifact="tests/test_lawvm_python_contract_1.py",
        parity_or_replacement=(
            "The contract package extracts static obligations only; it grants "
            "no replay or publication authority."
        ),
        deletion_trigger=(
            "Delete unused contract modules or wire them through a maintained "
            "contract-report consumer after obligation parity is proven."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.public_schema_ratification",
        classification="test_only_live",
        owner="public-reliance/schema-boundary-ratification",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop adding universal schema-owner fields; land only per-boundary "
            "ratification records with census, version policy, migration "
            "evidence, and rebuild proof."
        ),
        banked_artifact="tests/test_public_schema_ratification.py",
        parity_or_replacement=(
            "Shared ratification machinery binds one named boundary owner; it "
            "does not mint mutation, replay, or universal schema authority."
        ),
        deletion_trigger=(
            "Wire through a maintained production schema-governance consumer "
            "or delete when a successor owner replaces this seam with parity."
        ),
    ),
    # lawvm.core.exact_node_replace_check{,.carriers,.check} — no longer here:
    # FI Packet 3 seals APPLIED exact whole-section REPLACE outcomes only after
    # ``require_checked_exact_node_replace_for_applied_seal`` accepts (evidence
    # only; never mutation authority). Legitimate one-way ratchet shrink:
    # frontier wired to production sealing.
    FrontierOwnership(
        module="lawvm.core.exact_node_replace_translation",
        classification="test_only_live",
        owner="ops/exact-node-replace-translation",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop widening reference obligations beyond the closed exact "
            "whole-node REPLACE family until a production sealing/account "
            "consumer admits the translation-validation account."
        ),
        banked_artifact="tests/test_exact_node_replace_translation.py",
        parity_or_replacement=(
            "Constructive reference cut + differential account are evidence "
            "only; agreement never grants mutation, replay, or serving authority."
        ),
        deletion_trigger=(
            "Wire through a maintained sealing/account consumer and shrink "
            "this frontier, or delete when a successor owner replaces it with parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.exact_node_replace_translation.carriers",
        classification="test_only_live",
        owner="ops/exact-node-replace-translation",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop adding public schema fields; keep *.internal.v0 carriers "
            "non-authorizing until an owned production consumer admits them."
        ),
        banked_artifact="tests/test_exact_node_replace_translation.py",
        parity_or_replacement=(
            "Translation-account carriers remain internal.v0 evidence objects."
        ),
        deletion_trigger=(
            "Retire with the package frontier when production admission binds "
            "these carriers."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.exact_node_replace_translation.reference",
        classification="test_only_live",
        owner="ops/exact-node-replace-translation",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop merging the reference cut into the Packet 1 checker "
            "implementation; the deliberate trust-cut split is the product."
        ),
        banked_artifact="tests/test_exact_node_replace_translation.py",
        parity_or_replacement=(
            "Reference semantics stay generative and root-recompute-free."
        ),
        deletion_trigger=(
            "Retire with the package frontier when production admission binds "
            "the reference cut, or delete if a successor replaces it with parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.exact_node_replace_translation.validate",
        classification="test_only_live",
        owner="ops/exact-node-replace-translation",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop treating TranslationCutsAgree as sealing permission; "
            "agreement is differential evidence only."
        ),
        banked_artifact="tests/test_exact_node_replace_translation.py",
        parity_or_replacement=(
            "Validator wraps the live Packet 1 checker as one cut only."
        ),
        deletion_trigger=(
            "Retire with the package frontier when a production consumer owns "
            "translation validation, or delete under parity replacement."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.immutable_source_snapshot",
        classification="test_only_live",
        owner="ops/immutable-source-snapshot",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop widening supported snapshot kinds until a production "
            "acquisition/compile consumer admits SupportedImmutableSourceSnapshot."
        ),
        banked_artifact="tests/test_immutable_source_snapshot.py",
        parity_or_replacement=(
            "Supported immutable snapshots bind exact-byte or sealed "
            "bundle-version identity only; live locators and designation "
            "axes remain unsupported residuals."
        ),
        deletion_trigger=(
            "Wire through a maintained source-admission consumer and shrink "
            "this frontier, or delete if a successor owner replaces it with parity."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.immutable_source_snapshot.snapshot",
        classification="test_only_live",
        owner="ops/immutable-source-snapshot",
        expires_on=date(2026, 10, 31),
        stop_condition=(
            "Stop adding snapshot residual codes until production admission "
            "consumes SnapshotSupportDecision."
        ),
        banked_artifact="tests/test_immutable_source_snapshot.py",
        parity_or_replacement=(
            "Admission decisions are evidence only and never authorize replay."
        ),
        deletion_trigger=(
            "Retire with the package frontier when production admission binds "
            "these carriers."
        ),
    ),
    FrontierOwnership(
        module="lawvm.core.assurance_case_composition",
        classification="dead",
        owner="core/assurance-case-composition",
        expires_on=date(2026, 11, 30),
        stop_condition=(
            "Stop widening the consolidation/currentness composition pilot "
            "until a maintained public-claim or reliance consumer binds "
            "compose_consolidation_currentness_case without minting authority."
        ),
        banked_artifact="tests/test_assurance_case_composition.py",
        parity_or_replacement=(
            "Internal premise-graph composition rejects incoherent sealed "
            "accounts with typed defeaters; disposition is evidence-only and "
            "never grants mutation or replay authority."
        ),
        deletion_trigger=(
            "Wire through a maintained claim-composition consumer and shrink "
            "this frontier, or delete if a ratified successor owner replaces "
            "the pilot with parity."
        ),
    ),
)

# Keep the existing dead-set accounting contract while requiring every new
# frontier to carry the richer ownership record above.
DEAD_ALLOWLIST.update(
    {
        row.module: (
            f"{row.owner}; expires {row.expires_on.isoformat()}; "
            f"{row.deletion_trigger}"
        )
        for row in FRONTIER_OWNERSHIP
        if row.classification == "dead"
    }
)


def _load_baseline() -> dict[str, Any]:
    path = _REPO_ROOT / _INV.BASELINE_PATH
    assert path.exists(), (
        f"Missing module-role baseline at {path}. Generate it with "
        "`uv run python scripts/inventory_module_roles.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


# Defer the expensive whole-tree AST/import scan until the architecture ratchet
# actually executes.  Keeping the same one-entry memo preserves one exact scan
# for all assertions while removing it from pytest module import/collection.
@lru_cache(maxsize=1)
def _state() -> dict[str, Any]:
    return _INV.scan_module_roles(_REPO_ROOT)


# ---------------------------------------------------------------------------
# Baseline integrity
# ---------------------------------------------------------------------------


class TestBaselineIntegrity:
    def test_import_graph_cache_reuses_current_source_tree(self) -> None:
        """Whole-graph ratchets share one AST inventory per tree version."""
        src_root = _REPO_ROOT / "src"
        first = _INV.build_import_graph(src_root)
        second = _INV.build_import_graph(src_root)
        assert first is second

    def test_import_graph_cache_invalidates_source_edits(self, tmp_path: Path) -> None:
        src_root = tmp_path / "src"
        src_root.mkdir()
        (src_root / "foo.py").write_text("import bar\n", encoding="utf-8")
        (src_root / "bar.py").write_text("VALUE = 1\n", encoding="utf-8")

        first = _INV.build_import_graph(src_root)
        assert "bar" in first["edges"]["foo"]

        (src_root / "foo.py").write_text("pass\n", encoding="utf-8")
        second = _INV.build_import_graph(src_root)

        assert second is not first
        assert second["edges"]["foo"] == []

    def test_import_graph_persistent_cache_round_trip(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        src_root = tmp_path / "src"
        src_root.mkdir()
        (src_root / "foo.py").write_text("import bar\n", encoding="utf-8")
        (src_root / "bar.py").write_text("VALUE = 1\n", encoding="utf-8")
        cache_dir = tmp_path / "cache"
        monkeypatch.setenv(_INV.IMPORT_GRAPH_CACHE_ENV, str(cache_dir))

        first = _INV.build_import_graph(src_root)
        _INV._build_import_graph_cached.cache_clear()
        second = _INV.build_import_graph(src_root)

        assert second == first
        assert second is not first
        assert list(cache_dir.glob("*.json"))

    def test_import_graph_corrupt_persistent_cache_recomputes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        src_root = tmp_path / "src"
        src_root.mkdir()
        (src_root / "foo.py").write_text("import bar\n", encoding="utf-8")
        (src_root / "bar.py").write_text("VALUE = 1\n", encoding="utf-8")
        cache_dir = tmp_path / "cache"
        monkeypatch.setenv(_INV.IMPORT_GRAPH_CACHE_ENV, str(cache_dir))

        _INV.build_import_graph(src_root)
        cache_path = next(cache_dir.glob("*.json"))
        cache_path.write_text("{\"schema\": \"wrong\"}\n", encoding="utf-8")
        _INV._build_import_graph_cached.cache_clear()

        rebuilt = _INV.build_import_graph(src_root)
        assert rebuilt["edges"]["foo"] == ["bar"]
        assert cache_path.read_text(encoding="utf-8").startswith("{\"graph\":")

    def test_import_graph_persistent_cache_tracks_added_and_deleted_modules(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A cache hit may never hide an added or removed source module."""

        src_root = tmp_path / "src"
        src_root.mkdir()
        (src_root / "foo.py").write_text("import bar\n", encoding="utf-8")
        (src_root / "bar.py").write_text("VALUE = 1\n", encoding="utf-8")
        cache_dir = tmp_path / "cache"
        monkeypatch.setenv(_INV.IMPORT_GRAPH_CACHE_ENV, str(cache_dir))

        initial = _INV.build_import_graph(src_root)
        assert initial["modules"] == ["bar", "foo"]

        (src_root / "new.py").write_text("import foo\n", encoding="utf-8")
        _INV._build_import_graph_cached.cache_clear()
        with_added = _INV.build_import_graph(src_root)
        assert "new" in with_added["modules"]
        assert with_added["edges"]["new"] == ["foo"]

        (src_root / "bar.py").unlink()
        _INV._build_import_graph_cached.cache_clear()
        after_delete = _INV.build_import_graph(src_root)
        assert "bar" not in after_delete["modules"]
        assert after_delete["edges"]["foo"] == []

    def test_import_graph_persistent_cache_tracks_rename(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A rename changes the module population, not only an edge list."""

        src_root = tmp_path / "src"
        src_root.mkdir()
        (src_root / "foo.py").write_text("import old\n", encoding="utf-8")
        (src_root / "old.py").write_text("VALUE = 1\n", encoding="utf-8")
        cache_dir = tmp_path / "cache"
        monkeypatch.setenv(_INV.IMPORT_GRAPH_CACHE_ENV, str(cache_dir))

        first = _INV.build_import_graph(src_root)
        assert first["edges"]["foo"] == ["old"]

        (src_root / "old.py").rename(src_root / "new.py")
        (src_root / "foo.py").write_text("import new\n", encoding="utf-8")
        _INV._build_import_graph_cached.cache_clear()
        renamed = _INV.build_import_graph(src_root)
        assert "old" not in renamed["modules"]
        assert "new" in renamed["modules"]
        assert renamed["edges"]["foo"] == ["new"]

    def test_import_graph_persistent_cache_retains_parse_failure_until_fixed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Malformed source remains an explicit residual across cache reloads."""

        src_root = tmp_path / "src"
        src_root.mkdir()
        (src_root / "ok.py").write_text("VALUE = 1\n", encoding="utf-8")
        (src_root / "broken.py").write_text("def (\n", encoding="utf-8")
        cache_dir = tmp_path / "cache"
        monkeypatch.setenv(_INV.IMPORT_GRAPH_CACHE_ENV, str(cache_dir))

        failed = _INV.build_import_graph(src_root)
        assert len(failed["parse_failures"]) == 1
        _INV._build_import_graph_cached.cache_clear()
        reloaded = _INV.build_import_graph(src_root)
        assert reloaded["parse_failures"] == failed["parse_failures"]

        (src_root / "broken.py").write_text("VALUE = 2\n", encoding="utf-8")
        _INV._build_import_graph_cached.cache_clear()
        fixed = _INV.build_import_graph(src_root)
        assert fixed["parse_failures"] == []

    def test_baseline_counts_consistent(self) -> None:
        baseline = _load_baseline()
        counts = baseline["counts"]
        assert counts.get("dead", 0) == len(baseline["dead"]), (
            "Baseline dead count disagrees with the dead list; regenerate."
        )
        assert counts.get("test_only_live", 0) == len(baseline["test_only_live"]), (
            "Baseline test_only_live count disagrees with the list; regenerate."
        )

    def test_scan_has_no_parse_failures(self) -> None:
        assert not _state()["parse_failures"], (
            "AST parse failures while building the import graph:\n  "
            + "\n  ".join(_state()["parse_failures"])
        )

    def test_entrypoint_roots_present(self) -> None:
        # The canonical [project.scripts] roots must resolve to real modules; a
        # vanished root would silently shrink the live set.
        assert len(_state()["roots"]) == 8, (
            f"Expected 8 [project.scripts] entrypoint roots, got "
            f"{_state()['roots']}. A removed/renamed entrypoint would silently "
            "shrink the live set."
        )

    def test_frontier_ownership_is_explicit_and_time_bounded(self) -> None:
        assert FRONTIER_OWNERSHIP
        modules = {row.module for row in FRONTIER_OWNERSHIP}
        assert len(modules) == len(FRONTIER_OWNERSHIP)
        for row in FRONTIER_OWNERSHIP:
            record = _state()["modules"].get(row.module)
            assert record is not None, f"frontier module is missing: {row.module}"
            assert record["classification"] == row.classification, (
                f"frontier role drift for {row.module}: expected "
                f"{row.classification}, got {record['classification']}"
            )
            assert row.expires_on >= date.today(), (
                f"frontier ownership expired for {row.module}; either wire/delete "
                "the module or renew it with a reviewed stop condition"
            )
            for field_name in (
                "owner",
                "stop_condition",
                "banked_artifact",
                "parity_or_replacement",
                "deletion_trigger",
            ):
                assert getattr(row, field_name).strip(), (
                    f"frontier ownership field {field_name} is empty for {row.module}"
                )
            assert (_REPO_ROOT / row.banked_artifact).exists(), (
                f"frontier banked artifact is missing for {row.module}: "
                f"{row.banked_artifact}"
            )
        owned_test_only = {
            row.module
            for row in FRONTIER_OWNERSHIP
            if row.classification == "test_only_live"
        }
        missing_test_only = sorted(set(_state()["test_only_live"]) - owned_test_only)
        assert not missing_test_only, (
            "every test_only_live module needs an explicit, time-bounded frontier "
            "owner; missing rows: "
            + ", ".join(missing_test_only)
        )


# ---------------------------------------------------------------------------
# (a) The monotone ratchet — dead and test_only_live may only SHRINK.
# ---------------------------------------------------------------------------


class TestMonotoneShrinkOnly:
    def test_no_new_dead_module(self) -> None:
        baseline = _load_baseline()
        baseline_dead = set(baseline["dead"])
        current_dead = set(_state()["dead"])
        new_dead = sorted(current_dead - baseline_dead - set(DEAD_ALLOWLIST))
        if new_dead:
            pytest.fail(
                "\n[MODULE-ROLE RATCHET] NEW dead module(s) — reachable from no "
                "production entrypoint, no test importer, no registry/optional "
                "edge:\n  "
                + "\n  ".join(new_dead)
                + "\n\nThe `dead` population is one-way shrink-only. Either:\n"
                "  (1) WIRE the module into a production/test consumer (it then "
                "leaves the dead set), or\n"
                "  (2) DELETE it, or\n"
                "  (3) if it is a deliberate frontier module pending wiring, add "
                "it to DEAD_ALLOWLIST with a reason, or\n"
                "  (4) regenerate the baseline to acknowledge it:\n"
                "      uv run python scripts/inventory_module_roles.py "
                "--update-baseline\n"
                "(the baseline is a one-way ratchet; the dead set may only shrink)."
            )

    def test_no_new_test_only_live_module(self) -> None:
        baseline = _load_baseline()
        baseline_tol = set(baseline["test_only_live"])
        current_tol = set(_state()["test_only_live"])
        frontier_tol = {
            row.module
            for row in FRONTIER_OWNERSHIP
            if row.classification == "test_only_live"
        }
        new_tol = sorted(current_tol - baseline_tol - frontier_tol)
        if new_tol:
            pytest.fail(
                "\n[MODULE-ROLE RATCHET] NEW test-only-live module(s) — built and "
                "import-reachable but with NO production consumer:\n  "
                + "\n  ".join(new_tol)
                + "\n\nThe `test_only_live` population is one-way shrink-only "
                "(the unconsumed-producer set must not grow). Either wire the "
                "module to a production sink (promoting it to `live`), or — if "
                "this is a deliberate frontier addition — regenerate the "
                "baseline:\n"
                "      uv run python scripts/inventory_module_roles.py "
                "--update-baseline"
            )

    def test_baseline_must_be_lowered_when_dead_shrinks(self) -> None:
        """If a baselined dead/test-only module was wired or deleted, the baseline
        must be re-committed lower to lock the gain in (mirrors the deprecated
        ratchet's tighten-only direction)."""
        baseline = _load_baseline()
        current_dead = set(_state()["dead"])
        current_tol = set(_state()["test_only_live"])
        retired_dead = sorted(set(baseline["dead"]) - current_dead)
        retired_tol = sorted(set(baseline["test_only_live"]) - current_tol)
        if retired_dead or retired_tol:
            lines = []
            if retired_dead:
                lines.append("  dead retired: " + ", ".join(retired_dead))
            if retired_tol:
                lines.append("  test_only_live retired: " + ", ".join(retired_tol))
            pytest.fail(
                "\n[MODULE-ROLE RATCHET] Module(s) left the dead/test-only "
                "population — good work, but the baseline must be lowered to lock "
                "the gain in:\n"
                + "\n".join(lines)
                + "\n\nRegenerate and commit the baseline:\n"
                "      uv run python scripts/inventory_module_roles.py "
                "--update-baseline\n"
                "(the baseline is a one-way ratchet; it may only ever fall)."
            )


# ---------------------------------------------------------------------------
# (b) No unexplained dead module.
# ---------------------------------------------------------------------------


class TestNoUnexplainedDead:
    def test_every_dead_is_accounted(self) -> None:
        baseline = _load_baseline()
        baseline_dead = set(baseline["dead"])
        unexplained = sorted(
            m
            for m in _state()["dead"]
            if m not in baseline_dead and m not in DEAD_ALLOWLIST
        )
        assert not unexplained, (
            "\n[MODULE-ROLE RATCHET] dead module(s) with no account (not in the "
            "baseline's acknowledged dead set, not in DEAD_ALLOWLIST):\n  "
            + "\n  ".join(unexplained)
            + "\n\nEvery dead module must be either wired, deleted, allowlisted, "
            "or acknowledged in a regenerated baseline."
        )


# ---------------------------------------------------------------------------
# (c) Trap fixtures — the edge-augmentation provably works.
# ---------------------------------------------------------------------------


class TestReplayDimension:
    """The replay dimension: replay_exercised is a GENERATED, SNAPSHOTTED fact.

    Import-reach answers "is this DEAD"; replay_exercised answers "does this RUN
    during replay".  Conflating them cost a 900s census to learn johtolause is
    ingest-phase (live, 0% replay) not dead.  These tests pin replay_exercised as
    a committed snapshot with flip-detection in BOTH directions and a guard
    fixture proving the dimension separates phase from deadness.
    """

    def test_replay_provenance_recorded(self) -> None:
        """The snapshot must carry provenance so it cannot go stale silently."""
        prov = _state()["replay_provenance"]
        for field in ("sha256", "corpus", "refresh_command", "module_count"):
            assert prov.get(field), (
                f"replay-coverage snapshot provenance missing {field!r}; the "
                "snapshot must record where it came from + how to refresh it "
                "(tests/data/replay_coverage_snapshot.json)."
            )
        snapshot = json.loads(
            Path("tests/data/replay_coverage_snapshot.json").read_text(encoding="utf-8")
        )
        assert prov["module_count"] == len(snapshot["coverage"])

    def test_replay_exercised_is_none_outside_finland(self) -> None:
        """Replay scope is the FI pipeline; non-Finland modules are N/A (None),
        never silently False."""
        rec = _state()["modules"]["lawvm.core.observation_registry"]
        assert rec["replay_exercised"] is None, (
            "A non-Finland module is outside the replay census scope; its "
            "replay_exercised must be None (N/A), not False."
        )

    def test_replay_exercised_snapshot_no_flip(self) -> None:
        """Flip-detection (BOTH directions): a module changing replay-exercised
        status without --update-baseline FAILS.  A replay-path module silently
        falling off = regression signal; an ingest module suddenly replay-hit =
        also worth a look."""
        baseline = _load_baseline()
        committed: dict[str, bool] = baseline["replay_exercised"]
        current = {
            mod: rec["replay_exercised"]
            for mod, rec in _state()["modules"].items()
            if rec["replay_exercised"] is not None
        }
        became_hot = sorted(
            m for m, v in current.items() if v and committed.get(m) is False
        )
        became_cold = sorted(
            m for m, v in current.items() if not v and committed.get(m) is True
        )
        new_in_scope = sorted(set(current) - set(committed))
        if became_hot or became_cold or new_in_scope:
            lines: list[str] = []
            if became_cold:
                lines.append(
                    "  replay-path modules that FELL OFF replay (cold now, "
                    "hot in snapshot) — possible regression:\n    "
                    + "\n    ".join(became_cold)
                )
            if became_hot:
                lines.append(
                    "  ingest modules now HIT by replay (hot now, cold in "
                    "snapshot) — worth a look:\n    " + "\n    ".join(became_hot)
                )
            if new_in_scope:
                lines.append(
                    "  Finland modules absent from the snapshot:\n    "
                    + "\n    ".join(new_in_scope)
                )
            pytest.fail(
                "\n[MODULE-ROLE REPLAY RATCHET] replay_exercised flipped vs the "
                "committed snapshot:\n"
                + "\n".join(lines)
                + "\n\nThe replay_exercised map is a snapshot. If this reflects a "
                "real change, refresh the replay-coverage snapshot "
                "(tests/data/replay_coverage_snapshot.json — see its "
                "provenance.refresh_command) and re-baseline:\n"
                "      uv run python scripts/inventory_module_roles.py "
                "--update-baseline"
            )

    def test_replay_counts_consistent(self) -> None:
        baseline = _load_baseline()
        rc = baseline["replay_counts"]
        re_map: dict[str, bool] = baseline["replay_exercised"]
        assert rc["in_scope"] == len(re_map)
        assert rc["exercised"] == sum(1 for v in re_map.values() if v)
        assert rc["cold"] == sum(1 for v in re_map.values() if not v)

    def test_live_replay_cold_population_named(self) -> None:
        """The 'live but ingest/analyze-phase' population is NAMED and non-empty —
        the thing that was confusing, now a checked fact."""
        cold = _state()["live_replay_cold"]
        assert cold, "live-but-replay-cold set is unexpectedly empty."
        # It is dominated by the known ingest/analyze-phase subpackages.
        phase_prefixes = (
            "lawvm.finland.johtolause",
            "lawvm.finland.references",
            "lawvm.finland.legal_surface",
        )
        in_phase = [m for m in cold if m.startswith(phase_prefixes)]
        assert in_phase, (
            "The live-but-replay-cold set must contain the known ingest/"
            "analyze-phase modules (johtolause/references/legal_surface)."
        )

    def test_known_ingest_module_is_live_and_replay_cold(self) -> None:
        """GUARD FIXTURE: a known ingest-phase module classifies LIVE +
        replay_exercised=False — proving the dimension correctly distinguishes
        PHASE from DEADNESS.  references.defined_terms is import-reachable from a
        production consumer (live) yet 0% executed under replay (ingest-phase)."""
        rec = _state()["modules"]["lawvm.finland.references.defined_terms"]
        assert rec["classification"] == "live", (
            f"references.defined_terms must be LIVE (production-imported), got "
            f"{rec!r}."
        )
        assert rec["replay_exercised"] is False, (
            f"references.defined_terms is ingest-phase: live but NOT exercised "
            f"under replay. Got replay_exercised={rec['replay_exercised']!r}. "
            "If replay now reaches it, refresh the snapshot + re-baseline."
        )
        assert rec["replay_exercised"] is not None, (
            "An ingest-phase Finland module must have a concrete replay_exercised "
            "fact (not None); the replay dimension applies to it."
        )


class TestStaticAnalysisTraps:
    def test_fi_conformance_fixtures_are_test_support_only(self) -> None:
        """The reviewed FI conformance population must not return to ``src``."""
        assert not any(
            module.startswith("lawvm.finland.conformance_corpus")
            for module in _state()["modules"]
        )
        assert (_REPO_ROOT / "tests/fi_conformance_corpus").is_dir()

    def test_qwen_local_is_not_dead(self) -> None:
        """Trap #2: env-gated optional backend, 0% coverage EXPECTED, not dead."""
        record = _state()["modules"]["lawvm.finland.llm_backends.qwen_local"]
        assert record["classification"] != "dead", (
            f"qwen_local is an env-gated optional backend and must NOT classify "
            f"dead, got {record!r}."
        )

    def test_qwen_local_in_optional_backend_allowlist(self) -> None:
        assert (
            "lawvm.finland.llm_backends.qwen_local"
            in _INV.OPTIONAL_BACKEND_MODULES
        ), "qwen_local must be in the OPTIONAL_BACKEND_MODULES allowlist."

    def test_generated_resource_package_is_live(self) -> None:
        """Guard the production ``importlib.resources.files`` package edge.

        ``act_name_registry`` consumes the generated JSON resource package via
        a module-level package-name constant rather than a Python import.  A
        role census that ignores that literal resource edge falsely classifies
        the package marker as dead and invites an unsafe deletion of the
        generated registry.
        """
        record = _state()["modules"]["lawvm.us_federal.generated"]
        assert record["classification"] == "live", record
        graph = _INV.build_import_graph(_REPO_ROOT / "src")
        assert "lawvm.us_federal.generated" in graph["edges"].get(
            "lawvm.us_federal.act_name_registry", []
        )


# ---------------------------------------------------------------------------
# Guard liveness — drive synthetic inputs through the PRODUCTION scan helpers so
# the gate provably (i) flags a newly-dead module, (ii) keeps a registry-edge
# module live, (iii) propagates reachability up to package markers. Mandatory per
# tests/test_regex_ratchet.py / test_deprecated_callsite_ratchet.py.
# ---------------------------------------------------------------------------


class TestRatchetGuardLiveness:
    def test_bfs_flags_isolated_module_dead(self) -> None:
        """A module reached by no edge is not in the reachable set."""
        edges = {"root": {"a"}, "a": set(), "orphan": set()}
        reached = _INV._bfs({"root"}, edges)
        assert "a" in reached
        assert "orphan" not in reached, (
            "BFS must NOT reach an isolated module — the dead-detection signal."
        )

    def test_bfs_follows_registry_edge_keeps_module_live(self) -> None:
        """A module with no import edge BUT a synthetic registry edge is reached —
        the generic registry-owner mechanism in miniature."""
        edges = {
            "root": {"observation_registry"},
            "observation_registry": {"owned_module"},  # synthetic registry edge
            "owned_module": set(),
        }
        reached = _INV._bfs({"root"}, edges)
        assert "owned_module" in reached, (
            "BFS must follow the synthetic registry edge to keep the owned module "
            "live (otherwise registry-only owners falsely die)."
        )

    def test_owner_string_resolves_unique_leaf(self) -> None:
        all_mods = {"lawvm.finland.registry_owned", "lawvm.core.x"}
        leaf_index = {
            "registry_owned": ["lawvm.finland.registry_owned"],
            "x": ["lawvm.core.x"],
        }
        resolved = _INV._resolve_owner(
            "registry_owned", all_mods, leaf_index
        )
        assert resolved == "lawvm.finland.registry_owned"

    def test_owner_string_relative_dotted_resolves(self) -> None:
        all_mods = {"lawvm.finland.registry_owned"}
        leaf_index = {"registry_owned": ["lawvm.finland.registry_owned"]}
        resolved = _INV._resolve_owner(
            "finland.registry_owned", all_mods, leaf_index
        )
        assert resolved == "lawvm.finland.registry_owned", (
            "A relative-dotted owner (RECORDED_DEAD form) must resolve by "
            "prepending the package."
        )

    def test_ambiguous_owner_string_is_unresolved(self) -> None:
        """An owner leaf shared by >1 module does NOT resolve — it becomes a typed
        residual, never silently bound to the wrong module."""
        all_mods = {"lawvm.a.grafter", "lawvm.b.grafter"}
        leaf_index = {"grafter": ["lawvm.a.grafter", "lawvm.b.grafter"]}
        resolved = _INV._resolve_owner("grafter", all_mods, leaf_index)
        assert resolved is None, (
            "An ambiguous owner leaf must NOT resolve (it is reported as a "
            "residual instead of being bound to an arbitrary module)."
        )

    def test_literal_resource_edge_requires_stable_module_level_binding(
        self, tmp_path: Path
    ) -> None:
        """The resource edge is admitted only for a stable literal package name."""
        src_root = tmp_path / "src"
        package = src_root / "lawvm" / "generated"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("\n", encoding="utf-8")
        (src_root / "consumer.py").write_text(
            "import importlib.resources\n"
            "_PACKAGE = 'lawvm.generated'\n"
            "importlib.resources.files(_PACKAGE)\n",
            encoding="utf-8",
        )
        stable = _INV.build_import_graph(src_root)
        assert "lawvm.generated" in stable["edges"]["consumer"]

        (src_root / "consumer.py").write_text(
            "import importlib.resources\n"
            "_PACKAGE = 'lawvm.generated'\n"
            "_PACKAGE = getenv('LAWVM_PACKAGE')\n"
            "importlib.resources.files(_PACKAGE)\n",
            encoding="utf-8",
        )
        unstable = _INV.build_import_graph(src_root)
        assert "lawvm.generated" not in unstable["edges"]["consumer"]

    def test_literal_dynamic_import_edge_requires_stable_module_level_binding(
        self, tmp_path: Path
    ) -> None:
        """Literal ``import_module`` targets remain visible to role census.

        A lazy import is still a production dependency when its target is a
        stable module-level string.  The scanner must retain that edge, while
        an unknown/reassigned binding remains a typed unresolved target rather
        than being guessed into the production graph.
        """
        src_root = tmp_path / "src"
        package = src_root / "lawvm" / "generated"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("\n", encoding="utf-8")
        (src_root / "consumer.py").write_text(
            "import importlib\n"
            "_MODULE = 'lawvm.generated'\n"
            "importlib.import_module(_MODULE)\n",
            encoding="utf-8",
        )
        stable = _INV.build_import_graph(src_root)
        assert "lawvm.generated" in stable["edges"]["consumer"]

        (src_root / "consumer.py").write_text(
            "import importlib\n"
            "_MODULE = 'lawvm.generated'\n"
            "_MODULE = getenv('LAWVM_MODULE')\n"
            "importlib.import_module(_MODULE)\n",
            encoding="utf-8",
        )
        unstable = _INV.build_import_graph(src_root)
        assert "lawvm.generated" not in unstable["edges"]["consumer"]
