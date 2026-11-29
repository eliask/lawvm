"""EXPERIMENTAL one-work certificate bundle writer (schema-pressure fixture).

Emits a complete ``lawvm.certificate.v0`` bundle directory for ONE Finnish
statute per notes/CERTIFICATE_SCHEMA_V0.md (spec_version 0.4.1) and
notes/CERTIFIED_TREE_TRANSITION_TRACE_V0.md (spec_version 0.3), within the
experimental-writer boundary of certificate spec §11.3:

* one Finnish legal work, ``closed_interval`` time scope, subsection or
  section granularity;
* all source bytes bundled from the local corpus (no URL-only references);
* one projection family: seam rows (``lawvm.provision_state.v1`` / the
  seam contract version owned by ``lawvm.provision_state_response``);
* transitions are DERIVED FROM OBSERVED STATE DIFFS (the certificate spec
  §10 experimental carve-out) — the engine's covering-state evolution per
  change date, exactly the shape ``export_transition_graph`` computes.

THE OUTPUT IS A BUNDLE-WRITER FIXTURE, NOT A PUBLICLY CHECKED CERTIFICATE.
Independent L3 trace and structural envelope checker models are retained at
``tests.fixtures.certificate_checker_model`` as test evidence; no maintained
production envelope or L3 admission consumer exists. Full source-to-operation
entailment (§7.2 family verification, L2) and public admission also remain
open. The writer-side self-check (:func:`verify_bundle`) recomputes every
committed root from the bundle artifacts so the WRITER cannot ship an
internally inconsistent bundle — it asserts nothing beyond the writer's own
consistency. Bundles MUST NOT be published or presented as checkable public
claims (certificate spec §10, §11.3).

The interim decisions this writer surfaced on first emission were ratified
(or resolved) into certificate spec 0.4.1 §11.4; remaining engine-surface
limits are marked with ``SPEC-NOTE:`` comments referencing the exact spec
section.
"""

import dataclasses
import hashlib
import json
from datetime import date as calendar_date
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, cast

from lawvm.core.certified_transition import certified_tree_transitions_from_receipt
from lawvm.core.certificate_hashing import (
    _rendered,
    _sha256_rendered,
    leaf_hash,
    projection_hash_view,  # noqa: F401 — re-exported for certificate tests
    projection_payload_hash,
)
from lawvm.api.domain import (
    _check_state_address_wire,
    check_state_payload_materialization_invariant,
    check_state_payload_status_relations,
)
from lawvm.core.effect_lifecycle import legal_address_wire
from lawvm.core.ir import LegalAddress
from lawvm.core.observation_registry import FINDING_REGISTRY, FindingSpec
from lawvm.core.provenance import SourceAnchor
from lawvm.core.stage_result import StageResult
from lawvm.core.temporal_scheduler import (
    OccupancyObservationKey,
    has_competing_window,
    matches_reconciled_occupancy,
    occupancy_observation_key,
)
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.provision_state_response import (
    DRAFT_SPEC_VERSION,
    ProvisionStateSpecVersion,
    SPEC_VERSION as _SEAM_CONTRACT_VERSION,
    _relevant_timeline_breaks,
    _timeline_integrity_payloads,
)
from lawvm.substrate.transition_graph_replay import (
    ReplayMaterializationCache,
    admitted_covering_units,
)
from lawvm.substrate.canonical_json import (
    canonical_json_bytes as _substrate_canonical_json_bytes,
)
from lawvm.timeline_integrity import (
    TimelineBreak,
    occupancy_address_from_detail,
    occupancy_display_labels,
    timeline_break_from_finding,
)

if TYPE_CHECKING:
    from lawvm.finland.apply_replay_authorization import ApplyOutcomeConsistency
    from lawvm.provision_state import ProvisionStateRuntime
from lawvm.tools.export_transition_graph import (
    DEFAULT_GRANULARITY,
    _canonical_statute_id,
    _engine_statute_id,
    _index_ops_by_date,
    _index_ops_by_expiry_date,
    _legal_op_summary,
    _ops_for_covering,
    materialize_oracle_tree,
    run_engine_replay,
    structural_subtree_hash,
)

# ---------------------------------------------------------------------------
# Frozen identifiers (certificate spec §3.1.1, §6; trace spec §4, §5.2, §8.2)
# ---------------------------------------------------------------------------

CERTIFICATE_SCHEMA = "lawvm.certificate.v0"
CERTIFICATE_SPEC_VERSION = "0.4.1"
TRACE_SPEC_VERSION = "0.3"
# One canonical owner for the seam contract version: certified projections
# must never disagree with the version the seam itself serves and hashes.
SEAM_SPEC_VERSION = _SEAM_CONTRACT_VERSION
SEAM_SCHEMA = "lawvm.provision_state.v1"
_SEAM_QUERY_TYPE = "governing"
_SEAM_QUERY_TERRITORY: None = None
PROFILE_ID = "fi.strict.current"
POLICY_ID = "lawvm.fi.default.v1"
HASH_PROFILE = "lawvm.hash.canonical_json.v1"
CHECKER_VERSION = "lawvm.checker.v0"
# BOOT-01 (Pro §3): honest name for the root set certificate_root commits — the
# FULL per-work temporal dossier root (all §3 subroots + policy-bindings trust
# root), NOT a sparse minimal-state pack.
CERTIFICATE_ROOT_PROFILE = "lawvm.certificate.full_work_dossier.v0"

D_CERT_ROOT = "lawvm.certificate.v0.root"
D_TRACE = "lawvm.certified_tree_transition_trace.v0"
D_TRANSITION = "lawvm.certified_tree_transition.v0"
D_SOURCE_BUNDLE = "lawvm.source_bundle.v0"
D_SOURCE_ARTIFACT = "lawvm.source_artifact.v0"
D_BASE_TREE = "lawvm.base_tree.v0"
D_CONTENT_BLOBS = "lawvm.content_blobs.v0"
D_CONTENT_BLOB = "lawvm.content_blob.v0"
D_STATE_ROOT = "lawvm.state_root.v0"
D_MATERIALIZATION = "lawvm.materialization_index.v0"
D_PROJECTION_SEAM = "lawvm.projection.seam.v0"
D_PROJECTION_ROOT = "lawvm.projection_root.v0"
D_RESIDUAL_LEDGER = "lawvm.residual_ledger.v0"
D_FINDING_LEDGER = "lawvm.finding_ledger.v0"
D_SOURCE_UNIT_COVERAGE = "lawvm.source_unit_coverage.v0"
D_POTENTIAL_OP_COVERAGE = "lawvm.potential_operation_coverage.v0"
D_COVERAGE = "lawvm.coverage.v0"
D_STRICT_PROFILE = "lawvm.strict_profile.v0"
D_INTERPRETATION_POLICY = "lawvm.interpretation_policy.v0"
D_PROJECTION_SPECS = "lawvm.projection_specs.v0"
D_DIAGNOSTIC_REGISTRY = "lawvm.diagnostic_registry.v0"
D_CHECKER_CONTRACT = "lawvm.checker_contract.v0"
# BOOT-01 (audit-invariant registry; Pro §2/§8): the (code × profile →
# blocks/qualifies/permits) disposition matrix, rooted INDEPENDENTLY of the
# diagnostic-registry rows so the certification fold's defining policy input is
# content-bound on its own. The matrix is re-derived from the engine
# (FINDING_REGISTRY + the pinned strict-profile fields), never trusted from a
# row's asserted profile_disposition.
D_DISPOSITION_MATRIX = "lawvm.disposition_matrix.v0"
# BOOT-01: the policy-bindings object — aggregates the content-addressed roots
# of EVERY policy input the certification fold depends on into one object whose
# root is committed in the certificate root set. A forged registry/profile/
# disposition matrix changes a bound root → changes policy_bindings_root →
# changes certificate_root (detectable). See `build_policy_bindings`.
D_POLICY_BINDINGS = "lawvm.policy_bindings.v0"
# Certificate spec §2.1: change_dates_root is a VALUE SET — raw ISO date
# strings under this domain, the one named exception to the digest-member
# rule of §3.1.1.
D_CHANGE_DATES = "lawvm.change_dates.v0"


def canonical_json_bytes(obj: Any) -> bytes:
    """Bundle-local canonical JSON bytes under the finite JSON grammar."""
    return _substrate_canonical_json_bytes(obj)

# StageResult endgame (WAIST #9): the per-stage account ledger. The dossier
# commits, ADDITIVELY beside the flat residual/finding/coverage roots, one
# subroot per pipeline stage's `core.stage_result.StageResult` account so a
# checker can attribute a divergence to a SPECIFIC stage. These roots aggregate
# the per-stage residual/finding/coverage subroots; they are NOT folded into the
# writer's flat §5.4 ledgers (which stay value-identical — 0-delta). See
# `core.stage_result_ledger` for the canonical row mapping.
D_STAGE_RESIDUAL_LEDGER = "lawvm.stage_residual_ledger.v0"
D_STAGE_FINDING_LEDGER = "lawvm.stage_finding_ledger.v0"
D_STAGE_COVERAGE = "lawvm.stage_coverage.v0"
D_STAGE_ACCOUNT = "lawvm.stage_account.v0"
D_STAGE_ACCOUNTS = "lawvm.stage_accounts.v0"
# WAIST #7 — the apply-outcome CONSISTENCY subroot (authority containment S0:
# EVIDENCE, never authority). Additive: with a CONSISTENT replay (the green-corpus
# default) its single leaf is value-stable and it NEVER folds into the flat
# residual/finding/coverage roots, so those stay value-identical (0-delta). The
# checker can read WHICH replay was inconsistent.
D_APPLY_OUTCOME_CONSISTENCY = "lawvm.apply_outcome_consistency.v0"

# Stage ids for the per-stage account ledger (WAIST #8/#9 live feeders).
STAGE_TIMELINE_MATERIALIZATION = "fi.timeline.materialization"
# StageResult endgame Wave-5: the remaining per-stage account ids routed
# into `stage_account_rows` so `verify_bundle` recomputes each one UNCONDITIONALLY
# (the WAIST #9 mechanism). All additive — 0-delta on the flat residual/finding/
# coverage roots; only `stage_accounts_root` gains members.
STAGE_SOURCE_IDENTITY = "fi.source.identity"  # #1
STAGE_STRUCTURE_WRITE_FOOTPRINT = "fi.structure.write_footprint"  # #3 (SEAM B)
STAGE_SOURCE_SYNTAX_FOREST = "fi.source_syntax.forest"  # #4 (SEAM A)
STAGE_LEGAL_SURFACE_GRAPH = "fi.legal_surface.graph"  # #5 (SEAM A)
STAGE_CANONICAL_OP_COMPILE = "fi.canonical_op.compile"  # #6 (SEAM B)
STAGE_PROJECTION_INTERLINKS = "fi.projection.interlinks"  # #10 (SEAM A)
STAGE_PROJECTION_OVERLAYS = "fi.projection.overlays"  # #10 (SEAM A)

# Certificate spec §3.5: bundle-local certificate-layer code (CERT.
# namespace) carried by kind=source_anchor_unavailable residuals (§5.4,
# trace spec §7).
SOURCE_ANCHOR_UNAVAILABLE_CODE = "CERT.SOURCE_ANCHOR_UNAVAILABLE"

# Bundle-local certificate-layer code (CERT. namespace) for the receipt
# consistency cross-check: a covering-state transition whose touched address
# is attributed to one or more landed ops, yet NO attributed op's WriteReceipt
# declares a footprint that explains the transition's target address. This is a
# genuine divergence between the two independent derivations — the per-date
# covering-frontier diff (what the certificate certifies) and the per-op landed
# receipts (what the apply boundary recorded). It is a NON-BLOCKING observation:
# it surfaces silent drift without softening the certificate or replacing either
# producer. Legitimate zero-receipt transitions (temporary-act lapse
# restorations, the enacted-base first materialization) carry no attributed ops
# and are NOT flagged — they are recorded as writer notes only.
RECEIPT_TRANSITION_DIVERGENCE_CODE = "CERT.RECEIPT_TRANSITION_DIVERGENCE"

# WAIST #7 firewall: a landed WriteReceipt carried into the dossier under a
# replay whose aggregate apply authority is NOT effect_execution_authorization (a neutral /
# un-granted ExecutionAuthorization, or a write that does not stand under the
# conservative apply gate). This BLOCKS the clean claim: an unauthorized replay
# cannot masquerade as an authoritative receipt/dossier (Pro §8 the authority
# firewall; Pro §10 "clean claims forbidden when scoped blocking residue exists").
UNAUTHORIZED_REPLAY_RECEIPT_CODE = "CERT.UNAUTHORIZED_REPLAY_RECEIPT"

# Certificate spec §3.4 + §3.5: per-family run-provenance exclusion list.
# The seam payload's `engine` block (git commit/dirty/repository) is
# excluded from the projection-hash input — visible in the artifact row,
# never hashed (mirrors seam spec §3.1's derived_state_hash exclusion).
SEAM_HASH_EXCLUDED_MEMBERS: Tuple[str, ...] = ("engine",)

# Certificate spec §5.4 typed blocking fixed-term codes mapped to
# kind=expiry_unverified (matches seam spec 0.2 §6.1, including
# TEMPORAL.DURATION_COMMENCEMENT_UNRESOLVED).
_EXPIRY_BLOCKING_CODES = frozenset(
    {
        "TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE",
        "TEMPORAL.FIXED_TERM_EXPIRY_AMBIGUOUS",
        "TEMPORAL.FIXED_TERM_EXPIRY_ANAPHORA_AMBIGUOUS",
        "TEMPORAL.DURATION_ARITHMETIC_AUTHORITY_MISSING",
        "TEMPORAL.DURATION_COMMENCEMENT_UNRESOLVED",
        "TEMPORAL.EVENT_BOUND_RESOLVER_MISSING",
        "TEMPORAL.EVENT_BOUND_OUT_OF_DOCTRINE",
        "TEMPORAL.SOURCE_IMPOSSIBLE_DATE",
    }
)

# Certificate spec §11.3 alias-migration example: the renamed universal code
# carries its deprecated surface-lexeme alias in registry metadata.
_DEPRECATED_ALIASES: Dict[str, Tuple[str, ...]] = {
    "TEMPORAL.NON_EXPIRY_VALIDITY_TEXT_SUPPRESSED": (
        "TEMPORAL.NON_VALIDITY_VOIMASSA_SUPPRESSED",
    ),
}

# StrictProfile channel gates: codes whose strict-profile disposition is
# governed by an explicit allows_* channel. When the channel is open the
# disposition softens from blocks to qualifies. (Writer-side approximation of
# the engine's verdict-rail composition; see module report.)
_PROFILE_GATED_CODES: Dict[str, str] = {
    "TIME.ESTIMATED_EFFECTIVE_DATE": "allows_estimated_dates",
    "PARSE.TARGET_GUESSING": "allows_target_guessing",
    "ELAB.OMISSION_EXPANSION": "allows_omission_expansion",
    "APPLY.UNCOVERED_BODY_RECOVERY": "allows_uncovered_body_recovery",
    "APPLY.FALLBACK_WHOLE_SECTION_REPLACE": "allows_fallback_whole_section_replace",
    "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION": "allows_context_dependent_anchor_resolution",
    "APPLY.WORD_SUBSTITUTION": "allows_word_substitution",
    "APPLY.SOURCE_CORRECTED_BY_PATCH": "allows_source_correction_rules",
}

# BOOT-01: bundle-local diagnostic codes (outside FINDING_REGISTRY) carry their
# canonical role here so the disposition matrix can derive their disposition by
# the SAME _profile_disposition rule the engine codes use — the disposition is
# never a row-authored literal. SOURCE_ANCHOR_UNAVAILABLE is special-cased in
# _profile_disposition (qualifies); RECEIPT_TRANSITION_DIVERGENCE is an
# observation (permits).
_BUNDLE_LOCAL_CODE_ROLES: Dict[str, str] = {
    SOURCE_ANCHOR_UNAVAILABLE_CODE: "obligation",
    RECEIPT_TRANSITION_DIVERGENCE_CODE: "observation",
}

_RESIDUAL_KINDS = (
    "expiry_unverified",
    "failed_operation",
    "manual_frontier",
    "source_pathology",
    "grounding_unclassified",
    "quirks_recovery",
    "unsupported_scoped_expiry",
    "source_anchor_unavailable",
)

# CERT-13 (emit-side registry-disposition gate). A local, engine-side WRITER
# guard identity — NOT a substrate-checker verdict code and NOT a runtime
# diagnostic in FINDING_REGISTRY. It names the single fail-closed refusal the
# writer performs before committing any residual/finding row: every emitted code
# must be registered in the pinned §3.5 diagnostic registry, must have a profile
# disposition in the engine-derived matrix, and no row may soften a matrix
# `blocks` disposition down to `permits`. This proves WRITER REFUSAL only; it
# does NOT establish independent checker correctness or certificate reliance. The
# INDEPENDENT substrate-side fail-closed program (src/lawvm/substrate/checker.py
# FIX-1/FIX-3 rows) is deferred and separate — CERT-13 does not duplicate it.
EMIT_REGISTRY_DISPOSITION_GATE = "CERT-13"


class BundleSpecError(ValueError):
    """A spec rule was violated while constructing bundle artifacts."""


class CertEmitDispositionRefusal(BundleSpecError):
    """CERT-13: the emit-side registry-disposition gate refused to write a row.

    Raised when an about-to-be-committed residual/finding row carries a code that
    is not in the pinned diagnostic registry, has no engine-derived profile
    disposition, or softens a matrix ``blocks`` disposition to ``permits``. This
    is a WRITER REFUSAL, not a checker verdict: it proves the writer will not
    emit such a row, nothing about downstream certificate reliance.
    """


class BundleSelfCheckError(AssertionError):
    """Writer-side self-check failed: a recomputed root or status disagrees.

    This is the WRITER's own consistency gate, not a checker verdict.
    """


# ---------------------------------------------------------------------------
# Canonical hash profile (certificate spec §3.1) and root constructors
# (certificate spec §3.1.1) — leaf/payload helpers owned by core.certificate_hashing
# ---------------------------------------------------------------------------


def list_root(domain: str, ordered_leaf_hashes: Sequence[str]) -> str:
    """``ListRoot(domain, ordered)`` per §3.1.1. Duplicate leaves are INVALID."""
    ordered = list(ordered_leaf_hashes)
    if len(set(ordered)) != len(ordered):
        raise BundleSpecError(f"duplicate leaf under ListRoot({domain!r}) — INVALID per spec §3.1.1")
    h = hashlib.sha256()
    h.update(b"lawvm:" + domain.encode("utf-8") + b":list\x00")
    h.update(canonical_json_bytes(ordered))
    return _rendered(h)


def set_root(domain: str, leaf_hashes: Iterable[str]) -> str:
    """``SetRoot(domain, leaves)`` per §3.1.1. Duplicate leaves are INVALID."""
    leaves = sorted(leaf_hashes)
    for a, b in zip(leaves, leaves[1:], strict=False):
        if a == b:
            raise BundleSpecError(f"duplicate leaf under SetRoot({domain!r}) — INVALID per spec §3.1.1")
    h = hashlib.sha256()
    h.update(b"lawvm:" + domain.encode("utf-8") + b":set\x00")
    h.update(canonical_json_bytes(leaves))
    return _rendered(h)


# ---------------------------------------------------------------------------
# StageResult endgame (WAIST #9): per-stage account subroots.
#
# Each pipeline stage's `core.stage_result.StageResult` account maps (via the
# canonical `core.stage_result_ledger` row mapping) onto three subroots built
# with the EXISTING leaf_hash/set_root vocabulary — no new hash machinery:
#
#   residual_subroot = set_root(D_STAGE_RESIDUAL_LEDGER, [leaf_hash(...) per row])
#   finding_subroot  = set_root(D_STAGE_FINDING_LEDGER,  [leaf_hash(...) per row])
#   coverage_subroot = leaf_hash(D_STAGE_COVERAGE, coverage_row)
#
# A per-stage `stage_account_root` commits the three together with the stage id;
# the aggregate `stage_accounts_root` is the set_root over the per-stage account
# roots. This is the additive attribution layer: with ZERO stages it is the
# empty set_root (a stable constant) and it never perturbs the flat
# residual/finding/coverage roots.
# ---------------------------------------------------------------------------


def stage_residual_subroot(rows: Sequence[Mapping[str, Any]]) -> str:
    """Subroot over one stage's canonical residual rows (order-independent set).

    ``StageResult``/``Residual`` permit duplicate residual records (no dedup), and
    ``residual_row`` drops distinguishing context, so two residuals differing only
    in dropped context map to identical rows. ``set_root`` has SET semantics — a
    repeated leaf is the same set member — so the leaf-hash list is de-duplicated
    before ``set_root`` (which rejects duplicate leaves). The committed root is
    unchanged when no duplicates exist (0-delta); without dedup an identical-row
    duplicate would crash the whole certificate build.
    """
    leaves = list(dict.fromkeys(leaf_hash(D_STAGE_RESIDUAL_LEDGER, row) for row in rows))
    return set_root(D_STAGE_RESIDUAL_LEDGER, leaves)


def stage_finding_subroot(rows: Sequence[Mapping[str, Any]]) -> str:
    """Subroot over one stage's canonical finding rows (order-independent set).

    Findings can likewise collapse to identical canonical rows; ``set_root`` is a
    SET so the leaf-hash list is de-duplicated first (0-delta when no duplicates,
    no crash when there are).
    """
    leaves = list(dict.fromkeys(leaf_hash(D_STAGE_FINDING_LEDGER, row) for row in rows))
    return set_root(D_STAGE_FINDING_LEDGER, leaves)


def stage_coverage_subroot(row: Mapping[str, Any]) -> str:
    """Subroot over one stage's canonical coverage row (single leaf)."""
    return leaf_hash(D_STAGE_COVERAGE, row)


def stage_account_root(account_row: Mapping[str, Any]) -> str:
    """Root committing one stage's three subroots + its stage id (a leaf)."""
    return leaf_hash(
        D_STAGE_ACCOUNT,
        {
            "stage": account_row["stage"],
            "residual_subroot": account_row["residual_subroot"],
            "finding_subroot": account_row["finding_subroot"],
            "coverage_subroot": account_row["coverage_subroot"],
        },
    )


def build_stage_account_row(stage_id: str, stage: StageResult[Any]) -> Dict[str, Any]:
    """Project ONE StageResult onto its committed stage-account row.

    The row carries the canonical residual/finding/coverage rows (so the artifact
    is self-evidencing — a checker reads WHAT was accounted, not just a hash) plus
    the three subroots and the per-stage account root the aggregate folds.
    """
    from lawvm.core.stage_result_ledger import (
        stage_coverage_row,
        stage_finding_rows,
        stage_residual_rows,
    )

    residual_rows = stage_residual_rows(stage)
    finding_rows = stage_finding_rows(stage)
    coverage = stage_coverage_row(stage)
    residual_subroot = stage_residual_subroot(residual_rows)
    finding_subroot = stage_finding_subroot(finding_rows)
    coverage_subroot = stage_coverage_subroot(coverage)
    row: Dict[str, Any] = {
        "stage": stage_id,
        "residual_rows": residual_rows,
        "finding_rows": finding_rows,
        "coverage_row": coverage,
        "residual_subroot": residual_subroot,
        "finding_subroot": finding_subroot,
        "coverage_subroot": coverage_subroot,
    }
    row["stage_account_root"] = stage_account_root(row)
    return row


def stage_accounts_root(account_rows: Sequence[Mapping[str, Any]]) -> str:
    """Aggregate root over the per-stage account roots (the additive layer).

    Order-independent set over the stage account roots. With zero stages this is
    the empty set_root under D_STAGE_ACCOUNTS — a stable constant — so an empty
    stage-account ledger never perturbs anything.
    """
    return set_root(
        D_STAGE_ACCOUNTS, [stage_account_root(row) for row in account_rows]
    )


def _verify_coverage_row_arithmetic(stage: str, coverage_row: Mapping[str, Any]) -> None:
    """Re-derive the coverage partition FROM the committed counts, not its hash.

    ``stage_coverage_subroot`` only proves the committed ``coverage_row`` hashes to
    its committed ``coverage_subroot`` (circular self-consistency). It never checks
    that the four classes actually sum to ``total`` nor that the committed
    ``is_partition`` matches the counts. So a forged row like ``{total:999,
    owned:0, benign:0, residual:0, violation:0, is_partition:true}`` would pass the
    hash recompute untouched. This re-derives both verdicts from the counts:

    * when totality is claimed, ``owned+benign+residual+violation`` MUST equal
      ``total`` (no leaked, unaccounted units);
    * the committed ``is_partition`` MUST equal the recomputed
      ``totality_claimed and partition_total == total`` (mirrors
      :meth:`CoverageCertificate.is_partition`).
    """
    owned = int(coverage_row.get("owned", 0))
    benign = int(coverage_row.get("benign", 0))
    residual = int(coverage_row.get("residual", 0))
    violation = int(coverage_row.get("violation", 0))
    total = int(coverage_row.get("total", 0))
    totality_claimed = bool(coverage_row.get("totality_claimed", False))
    partition_total = owned + benign + residual + violation
    if totality_claimed:
        _require(
            partition_total == total,
            f"stage {stage!r} coverage claims totality but its classes "
            f"({owned}+{benign}+{residual}+{violation}={partition_total}) do not "
            f"sum to total {total}",
        )
    recomputed_is_partition = totality_claimed and partition_total == total
    _require(
        bool(coverage_row.get("is_partition", False)) == recomputed_is_partition,
        f"stage {stage!r} coverage is_partition "
        f"{bool(coverage_row.get('is_partition', False))!r} does not recompute "
        f"from its counts (expected {recomputed_is_partition!r})",
    )


def _verify_stage_accounts(account_rows: Sequence[Mapping[str, Any]]) -> str:
    """Recompute the per-stage subroots FROM the committed rows and re-aggregate.

    The writer-side self-check consumer (`verify_bundle`): a stage account that
    was dropped/severed before the dossier, or whose committed subroot disagrees
    with its committed rows, makes this recompute diverge from the committed
    `stage_accounts_root` (BundleSelfCheckError) — the guard-liveness property.

    The coverage check is two-layered: the subroot recompute proves the committed
    coverage_row hashes to its committed coverage_subroot (self-consistency), and
    :func:`_verify_coverage_row_arithmetic` re-derives the partition/totality
    verdict from the counts so a forged row with inconsistent counts cannot pass.
    """
    for row in account_rows:
        _require(
            stage_residual_subroot(row["residual_rows"]) == row["residual_subroot"],
            f"stage {row['stage']!r} residual_subroot does not recompute from its rows",
        )
        _require(
            stage_finding_subroot(row["finding_rows"]) == row["finding_subroot"],
            f"stage {row['stage']!r} finding_subroot does not recompute from its rows",
        )
        _require(
            stage_coverage_subroot(row["coverage_row"]) == row["coverage_subroot"],
            f"stage {row['stage']!r} coverage_subroot does not recompute from its row",
        )
        _verify_coverage_row_arithmetic(row["stage"], row["coverage_row"])
        _require(
            stage_account_root(row) == row["stage_account_root"],
            f"stage {row['stage']!r} stage_account_root does not recompute from its subroots",
        )
    return stage_accounts_root(account_rows)


# StageResult endgame Wave-5 (ORCH-2): the stages whose BLOCKING residual
# contributes to the certificate status (the (C) closure — a broken-ref #5 or a
# dropped-universe-member #10 forces blocked). Their (D)-routed account is the
# reachable, tamper-checkable carrier of that blocking signal.
STATUS_CONTRIBUTING_STAGE_IDS = frozenset(
    {
        STAGE_LEGAL_SURFACE_GRAPH,
        STAGE_PROJECTION_INTERLINKS,
        STAGE_PROJECTION_OVERLAYS,
    }
)


def _committed_stage_blocking_residual_count(
    account_rows: Sequence[Mapping[str, Any]],
) -> int:
    """Count blocking residuals in the (C)-contributing committed stage rows.

    The verify-side recompute of :func:`_stage_blocking_residual_count`: it reads
    the COMMITTED ``residual_rows`` of the #5/#10 stage accounts (which
    ``_verify_stage_accounts`` has already proven recompute from their subroots) and
    counts the blocking ones. A tampered/forged #5/#10 row that drops a blocking
    residual changes the stage subroot (caught by ``_verify_stage_accounts``); a row
    that legitimately carries one forces ``blocked`` here — the genuine (C) bite.
    """
    count = 0
    for row in account_rows:
        if row.get("stage") not in STATUS_CONTRIBUTING_STAGE_IDS:
            continue
        count += sum(1 for r in row.get("residual_rows", []) if bool(r.get("blocking")))
    return count


def _fi_materialization_stage(
    bundle: Any,
    as_of: str,
    materialization_cache: ReplayMaterializationCache,
) -> "StageResult[Any]":
    """Return the FI PIT materialization `StageResult` for one boundary date.

    Mirrors `materialize_fi_transition_graph_tree` but keeps the FULL replay
    products so the carried `materialization_stage` (StageResult endgame WAIST #8)
    reaches the dossier instead of being discarded with everything-but-`.ir`. The
    coverage is the FI replay's own account (same materialization the rest of the
    bundle is built from) — no independent re-materialization that could diverge.
    The same instant returns that carried stage object. A retained required-effect
    influence account refuses a rebuild of a different subject.
    """
    from lawvm.finland.fi_product_construction import build_replay_products
    from lawvm.finland.transition_graph_replay import (
        FiRematerializationSubjectRefusal,
        fi_replay_subject_for_instant,
    )

    try:
        subject = fi_replay_subject_for_instant(bundle, as_of)
    except FiRematerializationSubjectRefusal as exc:
        raise BundleSpecError(str(exc)) from exc
    if subject is not None:
        stage = subject.materialization_stage
        if stage is None:
            raise BundleSpecError(
                "FI replay produced no materialization StageResult account for the "
                f"certificate date {as_of!r}; the materialization coverage cannot be "
                "routed into the dossier (the experimental writer requires the "
                "StageResult-carried materialization, not the discarding path)"
            )
        return stage

    result = bundle.result
    products = build_replay_products(
        ctx=result.ctx,
        statute_id=bundle.engine_id,
        replay_fold_state=result.products.replay_fold_state,
        lo_ops_out=bundle.lo_ops,
        as_of=as_of,
        expires_as_of=as_of,
        synthesize_repeal_placeholders=True,
        temporal_events=result.products.temporal_events,
        migration_events=result.products.migration_events,
        fold_backfill_preview_cache=materialization_cache.entry_cache,
    )
    stage = products.materialization_stage
    if stage is None:
        raise BundleSpecError(
            "FI replay produced no materialization StageResult account for the "
            f"certificate date {as_of!r}; the materialization coverage cannot be "
            "routed into the dossier (the experimental writer requires the "
            "StageResult-carried materialization, not the discarding path)"
        )
    return stage


def _materialization_coverage_violation(coverage_row: Mapping[str, Any]) -> int:
    """The committed unowned-signal violation count for a materialization stage."""
    return int(coverage_row.get("violation", 0))


def _require_clean_materialization_stage(stage: "StageResult[Any]") -> None:
    """Self-check: a degraded/violating materialization forbids a clean cert.

    The load-bearing branch (WAIST #8): the certificate claims totality over a
    fully-materialized work. If the materialization coverage is not a complete
    claimed partition, carries an unowned-signal violation (e.g.
    `degraded_missing_scope`), or carries a blocking residual, the writer MUST
    refuse to emit a clean dossier. RED if the coverage is severed back to the
    plain discarding path (the account would be the identity-clean default and
    this guard could never fire).
    """
    _require(
        stage.coverage.is_partition(),
        "materialization coverage does not form a complete total partition; a "
        "clean certificate cannot be claimed over an uncertified materialization",
    )
    _require(
        stage.coverage.violation == 0,
        "materialization coverage carries "
        f"{stage.coverage.violation} unowned-signal violation(s); a clean "
        "certificate cannot be claimed over a degraded materialization",
    )
    _require(
        not stage.has_blocking_residual(),
        "materialization stage carries a blocking residual; a clean certificate "
        "cannot be claimed over a degraded materialization",
    )


def _require_monotone_stage_residual_ledger(
    stage_account_rows: Sequence[Mapping[str, Any]],
) -> None:
    """Self-check (EV-03): no residual silently vanished across the per-stage fold.

    Drives the production EV-03 sweep over the committed per-stage account rows: a
    residual COUNTED in a stage's coverage ``violation`` class must have ≥1 BLOCKING
    residual record committed in that stage's ledger (and the dual). A non-monotone
    account is a producer/aggregator defect (a counted residual the ledger dropped,
    or a recorded residual the count forgot), never a corpus fact — so the writer
    refuses to emit a dossier over it rather than silently certifying a torn ledger.
    On the green corpus every stage carries ``violation == 0`` and no blocking
    residual → the sweep is empty (0-delta).
    """
    from lawvm.core.stage_residual_monotonicity import sweep_stage_residual_ledger

    findings = sweep_stage_residual_ledger(stage_account_rows)
    if findings:
        detail = "; ".join(f.detail for f in findings)
        raise BundleSpecError(
            "per-stage residual ledger is non-monotone (EV-03): " + detail
        )


def _require_self_evidencing_stage_residuals(
    stage_account_rows: Sequence[Mapping[str, Any]],
) -> None:
    """Self-check (EV-07): every committed source-text-failure residual carries its snippet.

    Sweeps the committed per-stage residual rows (each a
    :func:`lawvm.core.stage_result_ledger.residual_row` projection carrying ``kind`` +
    ``source_text``): a row whose ``kind`` is in the source-text-failure family
    (``unowned_violation`` / ``typed_residual``) with an empty ``source_text`` is an
    opaque diagnostic about unhandled source text. The writer refuses to emit a
    dossier carrying a snippet-less source-text-failure residual rather than
    committing an un-auditable ledger. On the green corpus the forest/surface
    producers set the verbatim text by construction → silent (0-delta).
    """
    from lawvm.core.diagnostic_self_evidencing import (
        DIAGNOSTIC_NOT_SELF_EVIDENCING,
        SOURCE_TEXT_FAILURE_KINDS,
    )

    offenders: List[str] = []
    for account_row in stage_account_rows:
        stage = str(account_row.get("stage", ""))
        for residual_row_dict in account_row.get("residual_rows", ()) or ():
            kind = str(residual_row_dict.get("kind", ""))
            if kind not in SOURCE_TEXT_FAILURE_KINDS:
                continue
            if str(residual_row_dict.get("source_text", "") or "").strip():
                continue
            offenders.append(
                f"stage {stage!r} residual (kind={kind!r}, "
                f"reason={residual_row_dict.get('reason', '')!r}) carries no snippet"
            )
    if offenders:
        raise BundleSpecError(
            f"{DIAGNOSTIC_NOT_SELF_EVIDENCING}: source-text-failure residual(s) "
            "without a verbatim offending snippet (not self-evidencing): "
            + "; ".join(offenders)
        )


def _verify_materialization_stage_clean(stage_account_rows: Sequence[Mapping[str, Any]]) -> None:
    """`verify_bundle` consumer: re-assert the materialization branch from rows.

    The writer-side recompute of :func:`_require_clean_materialization_stage` over
    the COMMITTED stage-account rows. A clean certificate MUST carry the
    materialization stage account with a complete claimed partition and clean
    coverage (no unowned-signal violation, no blocking residual). If the
    materialization coverage was severed before the dossier (the discarding
    path), the account is absent — also a failure here, so the un-sever cannot
    regress silently.
    """
    materialization_account = next(
        (
            row
            for row in stage_account_rows
            if row.get("stage") == STAGE_TIMELINE_MATERIALIZATION
        ),
        None,
    )
    _require(
        materialization_account is not None,
        "clean certificate is missing the "
        f"{STAGE_TIMELINE_MATERIALIZATION!r} stage account (the materialization "
        "coverage was not routed into the dossier)",
    )
    assert materialization_account is not None
    coverage_row = materialization_account["coverage_row"]
    _verify_coverage_row_arithmetic(
        STAGE_TIMELINE_MATERIALIZATION,
        coverage_row,
    )
    _require(
        bool(coverage_row.get("is_partition", False)),
        "clean certificate carries materialization coverage that is not a "
        "complete total partition; an uncertified materialization cannot be "
        "certified clean",
    )
    _require(
        _materialization_coverage_violation(coverage_row) == 0,
        "clean certificate carries a materialization coverage with "
        f"{_materialization_coverage_violation(coverage_row)} unowned-signal "
        "violation(s); a degraded materialization cannot be certified clean",
    )
    _require(
        not any(bool(r.get("blocking")) for r in materialization_account["residual_rows"]),
        "clean certificate carries a blocking materialization residual; a "
        "degraded materialization cannot be certified clean",
    )


# ---------------------------------------------------------------------------
# WAIST #7 — the apply/replay execution-authority firewall at the certificate.
# ---------------------------------------------------------------------------


def _fi_apply_outcome_consistency(bundle: Any) -> "ApplyOutcomeConsistency":
    """The per-replay apply-outcome CONSISTENCY evidence for this dossier.

    AUTHORITY CONTAINMENT (S0-03): RECOMPUTE, never trust the carrier by presence.
    The cert-side clean claim stands on a re-derivation from the strict primitives
    (``bundle.result.write_receipts`` + ``bundle.result.findings``) via
    :func:`assess_apply_outcome_consistency` — NOT on the virtual ``.consistent`` /
    ``.consistency_status`` of whatever object the producer carried. This is EVIDENCE,
    never authority — a landed result can prove consistency but never mint replay
    authority for a strict consolidated-law artifact.

    When a carrier IS present it is only ADMITTED as agreeing evidence, never trusted
    to win:

      * it must be an EXACT ``ApplyOutcomeConsistency`` (a subclass that overrides
        ``.consistent`` / ``.to_row`` is rejected — the overridable-waist forge); and
      * its committed row MUST byte-equal the re-derivation over the same
        receipts/findings.

    On ANY disagreement (wrong type or mismatched row) the writer FAILS CLOSED
    (``BundleSelfCheckError``): a forged/stale carrier can never bypass the
    re-derivation, and it can never be committed. The RE-DERIVED evidence is always
    the value returned (never the carried object), so the row/root the dossier
    commits is the trustworthy recomputation. On a faithful replay the carrier and
    the re-derivation are identical (0-delta).
    """
    from lawvm.finland.apply_replay_authorization import (
        ApplyOutcomeConsistency,
        assess_apply_outcome_consistency,
        landed_non_applied_write_dispositions,
    )

    result = bundle.result
    rederived = assess_apply_outcome_consistency(
        write_receipts=result.write_receipts,
        findings=result.findings,
        # P2-S0-02: re-derive the landed-write disposition conjunct from the SAME
        # ledger the carrier used (result.findings), so a landed non-APPLIED write
        # is structurally NOT CONSISTENT here too and carrier↔rederivation agree.
        landed_write_dispositions=landed_non_applied_write_dispositions(
            result.findings
        ),
    )
    carried = getattr(result.products, "apply_outcome_consistency", None)
    if carried is not None:
        if type(carried) is not ApplyOutcomeConsistency:
            raise BundleSelfCheckError(
                "carried apply-outcome consistency is not an exact "
                f"ApplyOutcomeConsistency (got {type(carried).__name__}); a subclass "
                "may override .consistent/.to_row and forge a clean claim — the "
                "carrier is not trusted by presence (authority containment S0-03)"
            )
        if carried.to_row() != rederived.to_row():
            raise BundleSelfCheckError(
                "carried apply-outcome consistency disagrees with the re-derivation "
                f"over the landed receipts/findings (carried={carried.to_row()}, "
                f"rederived={rederived.to_row()}); a landed result's consistency "
                "evidence is recomputed, never trusted by presence (S0-03)"
            )
    return rederived


# ---------------------------------------------------------------------------
# StageResult endgame Wave-5: the SEAM-A cert-side stage feeders. Each
# builds ONE StageResult account from artifacts the cert already holds (the
# enacted body bytes / the corpus store) and routes it into `stage_account_rows`
# so `_verify_stage_accounts` recomputes it UNCONDITIONALLY (checkable on the
# BLOCKED 482/2024). All additive read-offs of accounts the value path already
# produces — 0-delta on the flat roots.
# ---------------------------------------------------------------------------


def _fi_source_identity_stage(
    source_identities: Sequence[Mapping[str, Any]],
) -> "StageResult[None]":
    """Source-identity stage account (WAIST #1) from the witnessed reads in hand.

    Built from the SAME content-witnessed source identities the cert already read
    + content-hashed into ``source_bundle_root`` (no second read — 0-delta). The
    coverage is a single-class ``source_artifacts`` partition: every bundled source
    was read and content-addressed (``owned`` = number of bundled sources, zero
    residual/violation). The witness DIGESTS keep their unconditional content check
    on ``source_bundle_root`` (ORCH-3: no ledger evidence extension); this stage row
    is the per-stage checkable attribution the (D) goal demands.
    """
    from lawvm.core.stage_result import CoverageCertificate, StageResult

    total = len(source_identities)
    return StageResult(
        value=None,
        coverage=CoverageCertificate(
            unit="source_artifacts",
            total=total,
            owned=total,
            totality_claimed=True,
        ),
    )


def _fi_source_syntax_stage(
    surface_bundle: Any,
) -> "StageResult[Any]":
    """Source-syntax forest stage account (WAIST #4, SEAM A) over the #2 bundle.

    Mirrors :func:`graph_build._gate_forest_coverage` exactly: for each unit of the
    already-built #2 ``SourceSurfaceBundle`` assemble the forest as a typed
    StageResult and aggregate the token-partition accounts. For the v0 single
    whole-body unit this is a pure read-off of the SAME forest ``_gate_forest_coverage``
    builds — 0-delta. ``violation>0`` ⟺ a silent-unowned span; on the green corpus
    it is 0 (the residue rides as non-blocking ``typed_residual``). Per the #4 §LEDGER
    row the forest violation is the established totality-scoped frontier (NOT a
    clean-cert (C) gap), so this routes its account ONLY.
    """
    from lawvm.core.stage_result import (
        NEUTRAL_AUTHORITY,
        CoverageCertificate,
        StageResult,
    )
    from lawvm.finland.legal_surface.source_syntax_graph import (
        assemble_source_syntax_graph_staged,
    )

    owned = benign = residual_n = violation = 0
    residuals: list[Any] = []
    last_value: Any = None
    for unit in surface_bundle.units:
        forest_stage = assemble_source_syntax_graph_staged(
            subject=surface_bundle.subject, unit=unit
        )
        cov = forest_stage.coverage
        owned += cov.owned
        benign += cov.benign
        residual_n += cov.residual
        violation += cov.violation
        residuals.extend(forest_stage.residuals)
        last_value = forest_stage.value
    coverage = CoverageCertificate(
        unit="tokens",
        total=owned + benign + residual_n + violation,
        owned=owned,
        benign=benign,
        residual=residual_n,
        violation=violation,
        totality_claimed=True,
    )
    return StageResult(
        value=last_value,
        residuals=tuple(residuals),
        findings=(),
        coverage=coverage,
        authority=NEUTRAL_AUTHORITY,
    )


def _fi_legal_surface_graph_stage(body_bytes: bytes, statute_id: str) -> "StageResult[Any]":
    """Legal Surface Graph stage account (WAIST #5, SEAM A) from the enacted body.

    Calls the staged producer over the enacted body bytes the cert already bundled
    (``source_blobs[base_artifact_id]``). The ``value`` is byte-identical to the
    value-only ``build_legal_surface_graph``; the account carries the surface-node
    four-class partition + per-non-owned-node residuals (a ``broken`` ref →
    BLOCKING ``unowned_violation``). 0-delta D-routing; its blocking residual ALSO
    contributes to ``compute_certificate_status`` so a broken ref forces blocked
    (PART 2 status-contribution, reachable — NOT a clean-gated firewall).
    """
    from lawvm.finland.legal_surface.graph_build import build_legal_surface_graph_staged

    return build_legal_surface_graph_staged(body_bytes, statute_id)


def _fi_projection_stage(
    project_fn: Any, statute_id: str, corpus: Any
) -> "StageResult[None]":
    """Projection stage account (WAIST #10, SEAM A) wrapping a ``FiProjectionResult``.

    ``project_fn`` is ``_project_interlinks_for_statute`` or
    ``_project_overlays_for_statute``. The producer returns a ``FiProjectionResult``
    (a ``PartitionResult`` with ``.coverage``/``.residuals``); wrap it into a
    ``StageResult`` so ``build_stage_account_row`` can project it (ORCH-5: both
    interlinks + overlays are routed). A silently-dropped universe member rides as a
    BLOCKING ``projection_residual`` (``coverage.violation>0``); that blocking
    residual ALSO contributes to ``compute_certificate_status`` (PART 2). On
    482/2024 the statute XML is present → ``violation==0`` → 0-delta.
    """
    from lawvm.core.stage_result import NEUTRAL_AUTHORITY, StageResult

    proj = project_fn(statute_id, corpus)
    return StageResult(
        value=None,
        residuals=tuple(proj.residuals),
        findings=(),
        coverage=proj.coverage,
        authority=NEUTRAL_AUTHORITY,
    )


def _stage_blocking_residual_count(stages: Sequence[Tuple[str, "StageResult[Any]"]]) -> int:
    """Count blocking residuals across the (C)-contributing stages (#5, #10).

    PART 2 status-contribution (ORCH-2): a #5 broken-ref / #10 dropped-universe-
    member BLOCKING residual must UNCONDITIONALLY force ``certificate_status=blocked``
    (reachable, genuine (C) — NOT a clean-gated firewall that never fires on FI). The
    count is passed to :func:`compute_certificate_status` as EXTRA blocking residue;
    it does NOT fold into the flat ``residual_root`` (which stays value-identical), so
    on a clean contributing stage (``violation==0``, no blocking residual) the count
    is 0 → 0-delta.  A non-zero count keeps a blocked cert blocked and can never
    flip a clean one — if it did, that is a NEW-CORRECT finding.
    """
    count = 0
    for _stage_id, stage in stages:
        count += sum(1 for r in stage.residuals if getattr(r, "blocking", False))
    return count


def apply_outcome_consistency_row(consistency: "ApplyOutcomeConsistency") -> Dict[str, Any]:
    """Project the per-replay :class:`ApplyOutcomeConsistency` onto a committed row.

    Self-evidencing: it carries the typed consistency fields (a checker reads WHY
    the replay was/was not consistent), not just a flag. ``authorizes_mutation`` is
    hard ``False`` — this row is EVIDENCE, never authority (containment S0).
    """
    return consistency.to_row()


def apply_outcome_consistency_root(consistency: "ApplyOutcomeConsistency") -> str:
    """Subroot over the single per-replay apply-outcome-consistency row (additive).

    A single leaf under ``D_APPLY_OUTCOME_CONSISTENCY``; with a CONSISTENT replay
    (the green-corpus default) it is value-stable and never folds into the flat
    residual/finding/coverage roots (0-delta).
    """
    return leaf_hash(
        D_APPLY_OUTCOME_CONSISTENCY, apply_outcome_consistency_row(consistency)
    )


def _require_consistent_apply_outcome(consistency: "ApplyOutcomeConsistency") -> None:
    """Writer-side clean-claim gate (WAIST #7): inconsistency forbids a clean cert.

    AUTHORITY CONTAINMENT (S0). A clean dry-run dossier requires the per-replay
    apply outcome to be ``CONSISTENT`` (a write was observed AND every landed write
    stayed within its declared boundary AND no blocking apply finding fired). This
    is a CONSISTENCY predicate, NOT authority — it can never authorize a strict
    consolidated-law write. Two backwards cases are explicitly forbidden:

      * an ``INCONSISTENT`` outcome (a write landed outside the conservative apply
        boundary) cannot be certified clean; and
      * a ``NO_WRITE_OBSERVED`` outcome is NOT trivially clean (the old "empty AND
        authorizes" case §1.5) — a zero-write replay is a valid clean no-op only
        when an independently authorized ``AuthorizedNoOpDisposition`` exists, and
        no such independent authority exists yet.

    RED if the evidence is severed (would be ``NO_WRITE_OBSERVED``/``INCONSISTENT``
    and this guard fires) or if the gate is wired to ignore it.

    AUTHORITY CONTAINMENT (S0-03): the object must be an EXACT
    ``ApplyOutcomeConsistency`` (reject a lying subclass whose ``.consistent`` is
    overridden), and the clean verdict is RECOMPUTED from the strict boolean
    primitives, not read off the virtual ``.consistent`` property.
    """
    from lawvm.finland.apply_replay_authorization import (
        ApplyOutcomeConsistency,
        CONSISTENCY_STATUS_CONSISTENT,
    )

    _require(
        type(consistency) is ApplyOutcomeConsistency,
        "apply-outcome consistency is not an exact ApplyOutcomeConsistency "
        f"(got {type(consistency).__name__}); a subclass may override .consistent "
        "and forge a clean claim (authority containment S0-03)",
    )
    # Recompute the clean verdict from the strict boolean fields; do not trust the
    # virtual .consistent property. authorizes_mutation must be a hard False.
    recomputed_consistent = (
        consistency.write_observed is True
        and consistency.boundaries_respected is True
        and consistency.no_blocking_apply_finding is True
    )
    _require(
        consistency.authorizes_mutation is False,
        "apply-outcome consistency carries authorizes_mutation != False; "
        "consistency evidence NEVER authorizes a mutation (authority containment S0)",
    )
    _require(
        recomputed_consistent
        and consistency.consistency_status == CONSISTENCY_STATUS_CONSISTENT,
        "apply outcome is not CONSISTENT "
        f"(consistency_status={consistency.consistency_status}); a clean "
        "certificate cannot be claimed — an inconsistent or zero-write replay "
        "is not a clean transition (a zero-write no-op needs an independently "
        "authorized AuthorizedNoOpDisposition, which does not exist yet)",
    )


#: The EXACT, CLOSED key set of a committed apply-outcome-consistency row (P2-S0-05).
#: Mirrors ``ApplyOutcomeConsistency.to_row`` — the verifier rejects ANY row that is
#: not exactly this vocabulary, so no authority/capability field (or any stray key)
#: can ride along in the clean non-authority projection.
_APPLY_OUTCOME_CONSISTENCY_ROW_KEYS: frozenset[str] = frozenset(
    {
        "consistency_status",
        "write_observed",
        "boundaries_respected",
        "no_blocking_apply_finding",
        "all_landed_writes_applied",
        "authorizes_mutation",
    }
)


def _verify_apply_outcome_consistency_clean(
    consistency_rows: Sequence[Mapping[str, Any]],
) -> None:
    """`verify_bundle` consumer: re-assert the clean-claim from the COMMITTED row.

    The reader-side recompute of :func:`_require_consistent_apply_outcome` over the
    committed apply-outcome-consistency row. A clean certificate MUST carry exactly
    one row that RECOMPUTES to ``CONSISTENT`` from ALL of its strict boolean fields.
    If the evidence was severed before the dossier (dropped to
    ``NO_WRITE_OBSERVED``/``INCONSISTENT``), the recompute fails here, so the gate
    cannot regress silently. Raises :class:`BundleSelfCheckError`.

    AUTHORITY CONTAINMENT (S0-03): the committed row is checked by RE-DERIVING
    ``CONSISTENT`` from ``write_observed`` + ``boundaries_respected`` +
    ``no_blocking_apply_finding`` (each an EXACT ``True``) with ``authorizes_mutation``
    a hard ``False`` — not by trusting the author-written ``consistency_status``
    string. Any authority field/value in the row (a ``effect_execution_authorization`` key, or an
    ``authorizes_mutation`` other than ``False``) is rejected, and the row's own
    ``consistency_status`` must AGREE with the recomputation.
    """
    _require(
        len(consistency_rows) == 1,
        "clean certificate must carry exactly one apply-outcome-consistency row "
        f"(found {len(consistency_rows)}); the apply-outcome consistency was not "
        "routed into the dossier",
    )
    row = consistency_rows[0]
    # EXACT key set (P2-S0-05): the committed clean row is a CLOSED non-authority
    # projection. Any unexpected key — an authority field (``effect_execution_authorization`` /
    # ``grants_execution_permit`` / ``permit_status`` / a nested ``authority`` map)
    # OR any other stray key — is rejected: "no known authority key present" is NOT
    # proof of a clean row; the row must carry EXACTLY the declared vocabulary.
    _require(
        set(row.keys()) == _APPLY_OUTCOME_CONSISTENCY_ROW_KEYS,
        "apply-outcome-consistency row does not carry EXACTLY the declared "
        f"non-authority key set {sorted(_APPLY_OUTCOME_CONSISTENCY_ROW_KEYS)} "
        f"(got {sorted(map(str, row.keys()))}); an unexpected key (esp. an authority "
        "field like effect_execution_authorization/grants_execution_permit/permit_status/authority) "
        "is rejected — a clean row is a closed non-authority projection (S0-05)",
    )
    _require(
        row.get("authorizes_mutation") is False,
        "apply-outcome-consistency row carries authorizes_mutation != False; "
        "a landed result never mints replay/mutation authority (authority containment S0)",
    )
    # Recompute CONSISTENT from ALL strict boolean fields (each an EXACT True).
    write_observed = row.get("write_observed")
    boundaries_respected = row.get("boundaries_respected")
    no_blocking_apply_finding = row.get("no_blocking_apply_finding")
    all_landed_writes_applied = row.get("all_landed_writes_applied")
    _require(
        all(
            v is True
            for v in (
                write_observed,
                boundaries_respected,
                no_blocking_apply_finding,
                all_landed_writes_applied,
            )
        ),
        "clean certificate carries an apply-outcome-consistency row that recomputes "
        f"to NOT CONSISTENT (write_observed={write_observed!r}, "
        f"boundaries_respected={boundaries_respected!r}, "
        f"no_blocking_apply_finding={no_blocking_apply_finding!r}, "
        f"all_landed_writes_applied={all_landed_writes_applied!r}); an inconsistent "
        "or zero-write replay cannot be certified clean (a landed result never mints "
        "replay authority)",
    )
    # The author-written status string must AGREE with the recomputation.
    _require(
        row.get("consistency_status") == "CONSISTENT",
        "clean certificate carries an apply-outcome-consistency row whose "
        "consistency_status is NOT CONSISTENT; an inconsistent or zero-write replay "
        "cannot be certified clean (a landed result never mints replay authority)",
    )


def _plainify(value: Any, path: str = "") -> Any:
    """Convert frozen mappings/tuples from engine carriers into plain JSON values."""
    if isinstance(value, Mapping):
        return {str(k): _plainify(v, f"{path}.{k}") for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plainify(v, f"{path}[]") for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise BundleSpecError(f"non-JSON value of type {type(value).__name__} at {path or '<root>'}")


# ---------------------------------------------------------------------------
# Diagnostic registry manifest (certificate spec §3.5)
# ---------------------------------------------------------------------------


def _residual_kind_for_code(code: str, spec: Optional[FindingSpec]) -> str:
    """Map a diagnostic code to its §5.4 residual kind (total, deterministic)."""
    if code == SOURCE_ANCHOR_UNAVAILABLE_CODE:
        return "source_anchor_unavailable"
    if code in _EXPIRY_BLOCKING_CODES:
        return "expiry_unverified"
    if code == "TEMPORAL.SCOPED_FIXED_TERM_EXPIRY_UNSUPPORTED":
        return "unsupported_scoped_expiry"
    if code == "APPLY.FAILED_OPERATION":
        return "failed_operation"
    if spec is None:
        return "grounding_unclassified"
    if spec.family == "source_pathology":
        return "source_pathology"
    if spec.family == "recovery":
        return "quirks_recovery"
    if spec.family == "violation":
        return "failed_operation"
    if spec.family == "ambiguity":
        # Certificate spec §5.4: non-expiry blocking ambiguity findings
        # (e.g. TIME.TRIGGER_COVERAGE_INCOMPLETE) map to manual_frontier —
        # resolution awaits external/manual input.
        return "manual_frontier"
    return "grounding_unclassified"


def _profile_disposition(code: str, spec: Optional[FindingSpec], profile_fields: Mapping[str, Any]) -> str:
    """Derive the (code, fi.strict.current) disposition: blocks/qualifies/permits."""
    if code == SOURCE_ANCHOR_UNAVAILABLE_CODE:
        # Diff-derived experimental transitions carry no byte anchors; the
        # gap qualifies the asserted state — it never reads as clean.
        return "qualifies"
    if code == RECEIPT_TRANSITION_DIVERGENCE_CODE:
        # Bundle-local non-blocking observation (role=observation -> permits);
        # derived here so its disposition is never a row-authored literal.
        return "permits"
    if spec is None:
        raise BundleSpecError(f"unregistered diagnostic code {code!r} has no derivable disposition")
    gate = _PROFILE_GATED_CODES.get(code)
    if gate is not None and bool(profile_fields.get(gate, False)):
        return "qualifies"
    if spec.role == "violation":
        return "blocks"
    if spec.role == "obligation":
        if spec.default_enforcement in ("hard_fail", "strict_fail"):
            return "blocks"
        return "qualifies"
    # observation (and anything informational)
    return "permits"


def build_disposition_matrix(profile_fields: Mapping[str, Any]) -> Dict[str, Dict[str, str]]:
    """The canonical (code -> {profile_id: disposition}) matrix (BOOT-01).

    Derived from the engine ONLY — ``FINDING_REGISTRY`` plus the two bundle-local
    codes — evaluated through ``_profile_disposition`` under the pinned
    strict-profile fields. This is the SINGLE authority for a code's
    blocks/qualifies/permits disposition; the diagnostic-registry rows and the
    residual ``profile_effect`` copies both derive from it (Pro §8 item B: a row
    never author-controls its own disposition). The matrix is content-bound via
    :func:`disposition_matrix_root` into the policy-bindings object so a forged
    registry that flips a disposition cannot recompute clean (Pro §2 forge).
    """
    matrix: Dict[str, Dict[str, str]] = {}
    for code in sorted(FINDING_REGISTRY):
        spec = FINDING_REGISTRY[code]
        if spec.role == "barrier":
            # §3.5: barrier roles can never produce a runtime finding -> excluded
            # from the registry, so excluded from the matrix.
            continue
        matrix[code] = {PROFILE_ID: _profile_disposition(code, spec, profile_fields)}
    for code in _BUNDLE_LOCAL_CODE_ROLES:
        matrix[code] = {PROFILE_ID: _profile_disposition(code, None, profile_fields)}
    return matrix


def disposition_matrix_root(matrix: Mapping[str, Mapping[str, str]]) -> str:
    """Content-addressed root over the canonical disposition matrix (BOOT-01).

    A single leaf over the full matrix object: every (code, profile) cell is
    committed, so flipping any disposition (e.g. kind X from ``blocks`` to
    ``permits``) changes the root.
    """
    canonical = {code: dict(cells) for code, cells in matrix.items()}
    return leaf_hash(D_DISPOSITION_MATRIX, {"schema": D_DISPOSITION_MATRIX, "matrix": canonical})


def build_policy_bindings(
    *,
    diagnostic_registry_root: str,
    profile_manifest_root: str,
    disposition_matrix_root: str,
    source_policy_root: Optional[str],
    selection_profile_root: Optional[str],
) -> Dict[str, Any]:
    """Aggregate the certification fold's policy-input roots (BOOT-01, Pro §2).

    Every policy input the certification fold depends on is bound here by its
    content-addressed root. HONESTY (DUAL-01): a policy input with no real
    committed source object is bound as ``None`` (explicit absent marker), NOT a
    fabricated hash. The object's own root (:func:`leaf_hash` under
    ``D_POLICY_BINDINGS``) is committed into the certificate root set so a forged
    policy input flows through to ``certificate_root``.

    Bound (real committed objects): ``diagnostic_registry_root`` (the §3.5
    registry manifest), ``profile_manifest_root`` (the strict-profile manifest),
    ``disposition_matrix_root`` (the engine-derived disposition matrix),
    ``source_policy_root`` (the interpretation-policy manifest — the operative
    source/selection policy parameters this bundle was emitted under).

    Absent-with-reason: ``selection_profile_root`` — the engine has no reified
    selection-profile object DISTINCT from the interpretation policy (selection
    parameters live inside the interpretation-policy manifest already bound as
    ``source_policy_root``); binding a separate fabricated root would violate
    DUAL-01, so it is an explicit ``None``.
    """
    return {
        "schema": D_POLICY_BINDINGS,
        "diagnostic_registry_root": diagnostic_registry_root,
        "profile_manifest_root": profile_manifest_root,
        "disposition_matrix_root": disposition_matrix_root,
        "source_policy_root": source_policy_root,
        "selection_profile_root": selection_profile_root,
    }


def policy_bindings_root(bindings: Mapping[str, Any]) -> str:
    """Content-addressed root over the policy-bindings object (BOOT-01)."""
    return leaf_hash(D_POLICY_BINDINGS, bindings)


def build_diagnostic_registry_rows(profile_fields: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Emit §3.5 registry rows from the live engine observation registry.

    Registry "barrier" roles are strictness taxonomy metadata that can never
    appear on a runtime Finding; certificate spec §3.5 forbids registering
    codes whose role cannot produce a runtime finding, so they are excluded.

    BOOT-01 (item B): each row's ``profile_disposition`` is READ FROM the
    canonical engine-derived disposition matrix, never authored independently —
    a row cannot soften its own disposition out of step with the matrix.
    """
    matrix = build_disposition_matrix(profile_fields)
    rows: List[Dict[str, Any]] = []
    for code in sorted(FINDING_REGISTRY):
        spec = FINDING_REGISTRY[code]
        if spec.role == "barrier":
            continue
        is_fixed_term = spec.owner == "fixed_term_expiry"
        kind = _residual_kind_for_code(code, spec)
        allowed_kinds: List[str] = [kind] if spec.role in ("obligation", "violation") or is_fixed_term else []
        if code.startswith("uk_"):
            jurisdiction_scope = ["uk"]
        elif is_fixed_term:
            jurisdiction_scope = ["fi"]
        else:
            jurisdiction_scope = []
        rows.append(
            {
                "code": code,
                "canonical_semantic_code": code,
                "deprecated_aliases": list(_DEPRECATED_ALIASES.get(code, ())),
                "introduced_in": "lawvm.certificate.v0.4",
                "deprecated_in": None,
                "role": spec.role,
                "allowed_residual_kinds": allowed_kinds,
                "profile_disposition": dict(matrix[code]),
                "jurisdiction_scope": jurisdiction_scope,
                "doctrine_scope": ["fi.fixed_term_expiry.v1"] if is_fixed_term else [],
                "surface_language": "fi" if is_fixed_term else None,
                "surface_lexemes": (
                    ["voimassa"] if code == "TEMPORAL.NON_EXPIRY_VALIDITY_TEXT_SUPPRESSED" else []
                ),
            }
        )
    # Bundle-local writer code (see SOURCE_ANCHOR_UNAVAILABLE_CODE SPEC-GAP).
    rows.append(
        {
            "code": SOURCE_ANCHOR_UNAVAILABLE_CODE,
            "canonical_semantic_code": SOURCE_ANCHOR_UNAVAILABLE_CODE,
            "deprecated_aliases": [],
            "introduced_in": "lawvm.certificate.v0.4",
            "deprecated_in": None,
            "role": "obligation",
            "allowed_residual_kinds": ["source_anchor_unavailable"],
            "profile_disposition": dict(matrix[SOURCE_ANCHOR_UNAVAILABLE_CODE]),
            "jurisdiction_scope": [],
            "doctrine_scope": [],
            "surface_language": None,
            "surface_lexemes": [],
        }
    )
    # Bundle-local cross-check code: diff-vs-receipt divergence is a
    # non-blocking observation (role=observation -> profile permits). It never
    # produces a residual; it only ever appears in the finding ledger when a
    # genuine divergence is detected, so a consistent replay leaves every
    # committed root unchanged.
    rows.append(
        {
            "code": RECEIPT_TRANSITION_DIVERGENCE_CODE,
            "canonical_semantic_code": RECEIPT_TRANSITION_DIVERGENCE_CODE,
            "deprecated_aliases": [],
            "introduced_in": "lawvm.certificate.v0.4",
            "deprecated_in": None,
            "role": "observation",
            "allowed_residual_kinds": [],
            "profile_disposition": dict(matrix[RECEIPT_TRANSITION_DIVERGENCE_CODE]),
            "jurisdiction_scope": [],
            "doctrine_scope": [],
            "surface_language": None,
            "surface_lexemes": [],
        }
    )
    rows.sort(key=lambda r: r["code"])
    return rows


# ---------------------------------------------------------------------------
# Receipt consistency cross-check (diff-vs-receipt divergence detector)
# ---------------------------------------------------------------------------

# Every landed WriteReceipt footprint TreePath begins at the addressable body
# root, whose segment renders as ``hcontainer:/`` under the receipt address
# grammar. The certificate's covering-state ``target_address`` is rooted at the
# same body but WITHOUT that prefix (covering_units addresses are body-relative).
# Stripping the prefix puts both grammars in one comparable space.
_RECEIPT_BODY_ROOT_PREFIX = "hcontainer:/"


def _receipt_footprint_addresses(receipt: WriteReceipt) -> set[str]:
    """Body-relative covering addresses a receipt declares as touched.

    Returns the receipt's ``declared_footprint`` rendered in the certificate's
    ``target_address`` grammar (leading ``hcontainer:/`` body-root prefix
    stripped). Footprints that do not start at the body root are returned
    verbatim — that itself is a shape the cross-check will report as
    unexplained rather than silently coerce.
    """
    out: set[str] = set()
    for path in receipt.declared_footprint():
        rendered = receipt_address_string(path)
        if rendered.startswith(_RECEIPT_BODY_ROOT_PREFIX):
            rendered = rendered[len(_RECEIPT_BODY_ROOT_PREFIX):]
        if rendered:
            out.add(rendered)
    return out


def _address_explains(footprint_addr: str, target_addr: str) -> bool:
    """True when a receipt footprint address explains a transition target.

    A covering-unit transition at ``target_addr`` is explained by a receipt
    footprint at ``footprint_addr`` when the two addresses are equal, or one is
    an ancestor of the other in the slash-separated address tree — the same
    covering relation ``_ops_for_covering`` uses to attribute ops to transitions
    (a whole-section write explains its subsection transitions; a subsection
    write explains the section transition it tiles).
    """
    if footprint_addr == target_addr:
        return True
    return target_addr.startswith(footprint_addr + "/") or footprint_addr.startswith(
        target_addr + "/"
    )


def _target_address_at_granularity(addr: str, granularity: str) -> bool:
    """True when ``addr``'s deepest step matches the bundle covering ``granularity``.

    The typed producer emits one transition per receipt's declared footprint
    address; that address can be at a COARSER level than the bundle's covering
    units (a section-level op receipt whose footprint path is ``section:7`` at
    bundle granularity ``subsection``). Such a typed transition's address
    never appears in the verifier's folded state (state-diff emits at
    ``section:7/subsection:1`` only), so emitting it would fire a pre_hash
    mismatch. The typed producer falls back to state-diff in those cases
    (§1.12 reach-back exception for granularity-mismatched receipts).
    """
    if not addr:
        return False
    last_step = addr.rsplit("/", 1)[-1]
    if ":" not in last_step:
        return False
    return last_step.split(":", 1)[0] == granularity


def _covering_state_trace_hash(bare_hex: str) -> str:
    return ("sha256:" + bare_hex) if bare_hex else ""


def _trace_hash_from_receipt_digest(value: str) -> str:
    """Normalize a receipt-side digest to certified-core trace hash form."""
    if value == "":
        return ""
    if value.startswith("sha256:"):
        digest = value.removeprefix("sha256:")
        if len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest):
            return value
        raise ValueError(f"invalid sha256 digest: {value!r}")
    if len(value) == 64 and all(ch in "0123456789abcdef" for ch in value):
        return f"sha256:{value}"
    raise ValueError(f"receipt hash must be empty or a lowercase sha256 digest: {value!r}")


def _receipt_hash_pair_for_body_address(
    receipt: WriteReceipt, target_address: str
) -> tuple[str, str] | None:
    for path in receipt.declared_footprint():
        rendered = receipt_address_string(path)
        body_relative = rendered
        if body_relative.startswith(_RECEIPT_BODY_ROOT_PREFIX):
            body_relative = body_relative[len(_RECEIPT_BODY_ROOT_PREFIX) :]
        if body_relative != target_address:
            continue
        key = receipt_address_string(path)
        if key not in receipt.pre_hashes or key not in receipt.post_hashes:
            return None
        return (receipt.pre_hashes[key], receipt.post_hashes[key])
    return None


def _receipt_footprint_hashes_align_with_covering_state(
    receipt: WriteReceipt,
    target_address: str,
    prev_state_at_date: Mapping[str, str],
    cur_state_at_date: Mapping[str, str],
) -> bool:
    """True when receipt pre/post digests match covering-state at a boundary date."""
    pair = _receipt_hash_pair_for_body_address(receipt, target_address)
    if pair is None:
        return False
    pre_r, post_r = pair
    try:
        pre_trace = _trace_hash_from_receipt_digest(pre_r)
        post_trace = _trace_hash_from_receipt_digest(post_r)
    except ValueError:
        return False
    pre_cov = _covering_state_trace_hash(prev_state_at_date.get(target_address, ""))
    post_cov = _covering_state_trace_hash(cur_state_at_date.get(target_address, ""))
    return pre_trace == pre_cov and post_trace == post_cov


@dataclasses.dataclass(frozen=True, slots=True)
class _LoOpTraceLookups:
    """Per-op and per-source-statute effective dates for trace emission."""

    eff_date_by_sid: Dict[str, str]
    eff_date_by_op_id: Dict[str, str]
    source_artifact_by_op_id: Dict[str, str]


def _lo_op_trace_lookups(
    lo_ops: Sequence[Any],
    artifact_id_by_engine_sid: Mapping[str, str],
) -> _LoOpTraceLookups:
    """Build effective-date and source-artifact maps from landed lo_ops.

    Footprint-only typed transitions consume ``eff_date_by_op_id`` (per driving
    op). Verified-anchor typed transitions consume ``eff_date_by_sid`` (source
    statute's first-seen effective date in the replay stream).
    """
    eff_date_by_sid: Dict[str, str] = {}
    eff_date_by_op_id: Dict[str, str] = {}
    source_artifact_by_op_id: Dict[str, str] = {}
    for _lo_op in lo_ops:
        if _lo_op.source is None:
            continue
        _sid_raw = _lo_op.source.statute_id or ""
        _eff = _lo_op.source.effective or _lo_op.source.enacted or ""
        if _sid_raw and _eff:
            _sid = _engine_statute_id(_sid_raw)
            if _sid not in eff_date_by_sid:
                eff_date_by_sid[_sid] = _eff
        if _lo_op.op_id and _eff:
            eff_date_by_op_id.setdefault(_lo_op.op_id, _eff)
        if _lo_op.op_id and _sid_raw:
            _sid = _engine_statute_id(_sid_raw)
            _aid = artifact_id_by_engine_sid.get(_sid)
            if _aid is not None:
                source_artifact_by_op_id.setdefault(_lo_op.op_id, _aid)
    return _LoOpTraceLookups(
        eff_date_by_sid=eff_date_by_sid,
        eff_date_by_op_id=eff_date_by_op_id,
        source_artifact_by_op_id=source_artifact_by_op_id,
    )


def cross_check_transitions_against_receipts(
    *,
    transition_rows: Sequence[Mapping[str, Any]],
    op_transitions: Mapping[str, Sequence[str]],
    write_receipts: Sequence[WriteReceipt],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Cross-check covering-state transitions against landed write receipts.

    The certificate derives its transitions from per-date covering-frontier
    state diffs; the apply boundary records per-op ``WriteReceipt`` footprints.
    These are two independent derivations of the same landed reality. This
    check asserts they agree WITHOUT replacing either: for every transition
    that attributes to one or more ops, at least one attributed op's receipt
    must declare a footprint that explains the transition's target address.

    Returns ``(divergences, notes)``:

    * ``divergences`` — one detail dict per genuinely divergent transition
      (attributed ops present, but no attributed receipt footprint explains the
      target address). The caller turns each into a NON-BLOCKING
      ``CERT.RECEIPT_TRANSITION_DIVERGENCE`` finding.
    * ``notes`` — human-readable accounting of the legitimate zero-receipt
      transitions (no attributed ops: temporary-act lapse restoration, the
      enacted-base first materialization). These are recorded, never flagged.

    A consistent replay yields ``([], [<zero-receipt accounting>])`` — no
    findings, so every committed certificate root is unchanged.
    """
    receipt_by_op: Dict[str, List[WriteReceipt]] = {}
    for receipt in write_receipts:
        receipt_by_op.setdefault(receipt.op_id, []).append(receipt)

    ops_by_transition: Dict[str, List[str]] = {}
    for op_id, transition_ids in op_transitions.items():
        for transition_id in transition_ids:
            ops_by_transition.setdefault(transition_id, []).append(op_id)

    divergences: List[Dict[str, Any]] = []
    zero_receipt_count = 0
    for row in transition_rows:
        transition_id = row["transition_id"]
        target_addr = row["target_address"]
        attributed_ops = ops_by_transition.get(transition_id, [])
        if not attributed_ops:
            # Legitimate zero-receipt transition: temporary-act lapse
            # restoration (flags.temporary_expiry) or the enacted-base first
            # materialization (flags.created with no attributing op). No
            # receipt is expected; record, never flag.
            zero_receipt_count += 1
            continue

        explaining_footprints: set[str] = set()
        attributed_with_receipts = 0
        for op_id in attributed_ops:
            for receipt in receipt_by_op.get(op_id, ()):
                attributed_with_receipts += 1
                for footprint_addr in _receipt_footprint_addresses(receipt):
                    if _address_explains(footprint_addr, target_addr):
                        explaining_footprints.add(footprint_addr)

        if not explaining_footprints:
            divergences.append(
                {
                    "transition_id": transition_id,
                    "target_address": target_addr,
                    "effective_date": row["effective_date"],
                    "attributed_op_ids": sorted(attributed_ops),
                    "attributed_ops_with_receipts": attributed_with_receipts,
                    "detail": (
                        "covering-state transition attributes to ops "
                        f"{sorted(attributed_ops)} but no attributed write "
                        f"receipt declares a footprint explaining target "
                        f"address {target_addr!r}"
                    ),
                }
            )

    notes = [
        f"receipt cross-check: {len(transition_rows)} transitions; "
        f"{zero_receipt_count} legitimate zero-receipt (no attributed op); "
        f"{len(divergences)} diff-vs-receipt divergence(s)"
    ]
    return divergences, notes


# ---------------------------------------------------------------------------
# Scope intersection (certificate spec §5.3) and status algebra (§5.2, §5.5)
# ---------------------------------------------------------------------------


def _address_overlaps(residual_address: Optional[str], row_address: Optional[str]) -> bool:
    """Address overlap: null scopes everything; otherwise prefix in either direction."""
    if residual_address is None or row_address is None:
        return True
    if residual_address == row_address:
        return True
    return row_address.startswith(residual_address + "/") or residual_address.startswith(row_address + "/")


def _date_ranges_overlap(
    a: Tuple[Optional[str], Optional[str]],
    b: Tuple[Optional[str], Optional[str]],
) -> bool:
    """Half-open ISO-date interval overlap; ``None`` end = unbounded (§5.3)."""
    a_start, a_end = a
    b_start, b_end = b
    if a_end is not None and b_start is not None and a_end <= b_start:
        return False
    if b_end is not None and a_start is not None and b_end <= a_start:
        return False
    return True


def _is_real_iso_date(value: object) -> bool:
    """Return whether ``value`` is an exact canonical calendar date."""
    if type(value) is not str:
        return False
    try:
        parsed = calendar_date.fromisoformat(value)
    except ValueError:
        return False
    return parsed.isoformat() == value


def _seam_universe_intervals(
    boundary_dates: Sequence[str], terminal_bound: str
) -> Tuple[Tuple[str, str], ...]:
    """Derive the complete ordered §5.5 interval list from committed bounds."""
    return tuple(
        (
            start,
            boundary_dates[index + 1]
            if index + 1 < len(boundary_dates)
            else terminal_bound,
        )
        for index, start in enumerate(boundary_dates)
    )


def residual_intersects_row(
    residual: Mapping[str, Any],
    *,
    row_address: str,
    row_interval: Tuple[str, Optional[str]],
    row_interval_terminal_closed: bool = False,
) -> bool:
    scope = residual.get("scope") or {}
    date_range = scope.get("date_range") or [None, None]
    residual_range = (date_range[0], date_range[1])
    row_start, row_end = row_interval
    if row_interval_terminal_closed:
        # §5.5's terminal interval includes its declared end. With this
        # writer's time_scope.to == last boundary it is a one-date interval,
        # not an empty half-open range.
        temporal_overlap = (
            (residual_range[1] is None or row_start < residual_range[1])
            and (
                residual_range[0] is None
                or row_end is None
                or residual_range[0] <= row_end
            )
        )
    else:
        temporal_overlap = _date_ranges_overlap(residual_range, row_interval)
    return _address_overlaps(scope.get("address"), row_address) and temporal_overlap


def residual_effect(residual: Mapping[str, Any], profile_id: str) -> str:
    effect = (residual.get("profile_effect") or {}).get(profile_id)
    return effect if effect in ("blocks", "qualifies", "permits") else "permits"


_SEAM_TO_CERTIFICATION = {
    # §5.5 normative mapping over the seam status set (0.2 base; 0.4 adds the
    # blocking materialization_unverified status, which can never certify).
    "selected": "confirmed",
    "absent": "confirmed",
    # Inclusion + local-codec coherence only. Until the §7.2 family verifier
    # independently re-derives the fixed-term bound, an authored negative-state
    # row cannot enter the confirmed arm.
    "expired": "qualified",
    "expiry_unverified": "blocked",
    "address_not_found": "blocked",
    "ambiguous_address": "blocked",
    "invalid_address": "blocked",
    "ambiguous_missing_scope": "blocked",
    "ambiguous_equal_rank": "blocked",
    "materialization_unverified": "blocked",
    # A governing timeline-integrity break makes ANY selection outcome
    # unprovable at as_of (seam contract; served by the live runtime waist
    # the bundle row build shares) — the row can never certify.
    "timeline_unverified": "blocked",
    "unsupported_jurisdiction": "not_applicable",
}

# §5.5: the qualifying-residual override applies to live/absent assertions.
# Expired is already non-confirming under the pending §7.2 verifier boundary.
_QUALIFIABLE_SEAM_STATUSES = frozenset({"selected", "absent"})


def certification_status_for_row(
    seam_status: str,
    *,
    row_address: str,
    row_interval: Tuple[str, Optional[str]],
    residual_rows: Sequence[Mapping[str, Any]],
    profile_id: str = PROFILE_ID,
    row_interval_terminal_closed: bool = False,
) -> str:
    base = _SEAM_TO_CERTIFICATION.get(seam_status)
    if base is None:
        raise BundleSpecError(f"seam status {seam_status!r} has no §5.5 certification mapping")
    if base == "confirmed" and seam_status in _QUALIFIABLE_SEAM_STATUSES:
        for residual in residual_rows:
            if residual_effect(residual, profile_id) == "qualifies" and residual_intersects_row(
                residual,
                row_address=row_address,
                row_interval=row_interval,
                row_interval_terminal_closed=row_interval_terminal_closed,
            ):
                return "qualified"
    return base


def compute_certificate_status(
    *,
    residual_rows: Sequence[Mapping[str, Any]],
    certification_statuses: Sequence[str],
    registered_codes: frozenset[str],
    profile_id: str = PROFILE_ID,
    required_artifacts_present: bool = True,
    extra_blocking_residual_count: int = 0,
) -> str:
    """Certificate spec §5.2 status algebra — computed, never author-chosen.

    ``extra_blocking_residual_count`` (StageResult endgame Wave-5, ORCH-2): the
    number of BLOCKING per-stage residuals contributed by stages whose
    incompleteness must block a clean claim but whose residue does NOT fold into the
    flat ``residual_root`` (#5 broken refs, #10 dropped universe members). A non-zero
    count UNCONDITIONALLY forces ``blocked`` (a genuine stage-account blocker,
    independently witnessed) without perturbing the flat residual ledger (0-delta).
    """
    if not required_artifacts_present:
        return "blocked"
    if extra_blocking_residual_count > 0:
        return "blocked"
    for residual in residual_rows:
        code = residual.get("diagnostic_code") or ""
        if not code or code == "unclassified" or code not in registered_codes:
            return "blocked"
        if residual_effect(residual, profile_id) == "blocks":
            return "blocked"
    if any(status == "blocked" for status in certification_statuses):
        return "blocked"
    if any(status == "unknown" for status in certification_statuses):
        # unknown is INVALID inside a clean or qualified certificate (§5.5).
        return "blocked"
    if any(status == "qualified" for status in certification_statuses):
        return "qualified"
    return "clean"


# ---------------------------------------------------------------------------
# CERT-13 emit-side registry-disposition gate (writer fail-closed)
# ---------------------------------------------------------------------------


def enforce_emit_registry_disposition(
    *,
    finding_rows: Sequence[Mapping[str, Any]],
    residual_rows: Sequence[Mapping[str, Any]],
    registered_codes: frozenset[str],
    disposition_by_code: Mapping[str, str],
    profile_id: str = PROFILE_ID,
) -> None:
    """CERT-13: fail closed before committing any residual/finding row.

    The single, centralized emit-side refusal the writer performs over the FINAL
    finding + residual ledgers, just before their roots are computed. It refuses
    (raises :class:`CertEmitDispositionRefusal`) when a row would carry:

    * a diagnostic code that is empty or NOT in the pinned §3.5 diagnostic
      registry (``registered_codes``);
    * a code whose engine-derived profile disposition is missing (no entry in the
      disposition matrix, or a value outside the ``blocks``/``qualifies``/
      ``permits`` vocabulary);
    * a ``profile_effect`` for this profile that SOFTENS the engine matrix's
      ``blocks`` disposition down to ``permits`` (a profile may never demote a
      blocking code to permitting).

    ``blocks``→``qualifies`` is a legitimate profile-gated downgrade
    (``_PROFILE_GATED_CODES``) and is NOT refused here; only the ``blocks``→
    ``permits`` demotion is.

    HONESTY: this proves the writer REFUSES to emit such a row. It does NOT prove
    the independent substrate checker is correct, nor that a passing bundle is a
    reliable certificate. The independent substrate fail-closed program
    (``src/lawvm/substrate/checker.py``) is a separate deferred lane; this gate
    does not stand in for it.
    """

    def _check(row: Mapping[str, Any], ledger: str) -> None:
        code = str(row.get("diagnostic_code") or "")
        if not code or code not in registered_codes:
            raise CertEmitDispositionRefusal(
                f"{EMIT_REGISTRY_DISPOSITION_GATE}: refusing to emit {ledger} row with "
                f"unregistered diagnostic code {code!r} (not in the pinned §3.5 registry)"
            )
        disposition = disposition_by_code.get(code)
        if disposition not in ("blocks", "qualifies", "permits"):
            raise CertEmitDispositionRefusal(
                f"{EMIT_REGISTRY_DISPOSITION_GATE}: refusing to emit {ledger} row for code "
                f"{code!r} — engine profile disposition is missing/invalid ({disposition!r})"
            )
        effect = (row.get("profile_effect") or {}).get(profile_id)
        if effect is not None and disposition == "blocks" and effect == "permits":
            raise CertEmitDispositionRefusal(
                f"{EMIT_REGISTRY_DISPOSITION_GATE}: refusing to emit {ledger} row for code "
                f"{code!r} — profile {profile_id!r} softens a matrix `blocks` disposition to "
                "`permits` (a profile may never demote a blocking code to permitting)"
            )

    for row in finding_rows:
        _check(row, "finding")
    for row in residual_rows:
        _check(row, "residual")


# ---------------------------------------------------------------------------
# Bundle construction
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class BundleWriteResult:
    bundle_dir: str
    certificate_id: str
    build_id: str
    certificate_status: str
    statute_id: str
    title: str
    boundary_dates: List[str]
    transition_count: int
    seam_row_count: int
    residual_count: int
    finding_count: int
    roots: Dict[str, str]
    writer_notes: List[str]


def _artifact_id(engine_sid: str) -> str:
    year, num = engine_sid.split("/")
    return f"fi.finlex.alkup.{year}.{num}"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _seam_spec_hash(version: str = SEAM_SPEC_VERSION) -> str:
    filename = {
        "0.4": "SEAM_SPEC_PROVISION_STATE.md",
        "0.5": "SEAM_SPEC_PROVISION_STATE_V05.md",
    }[version]
    spec_path = _repo_root() / "notes" / filename
    if not spec_path.is_file():
        raise BundleSpecError(
            f"seam spec document not found at {spec_path}; cannot pin projection_spec_hash (§3.4)"
        )
    return _sha256_rendered(spec_path.read_bytes())


def _certified_core(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Trace spec §5.1 certified-core field set (hashed into transition_hash)."""
    return {
        "transition_id": row["transition_id"],
        "sequence": row["sequence"],
        "effective_date": row["effective_date"],
        "action": row["action"],
        "target_address": row["target_address"],
        "pre_hash": row["pre_hash"],
        "post_hash": row["post_hash"],
        "payload_hash": row["payload_hash"],
        "source_refs": row["source_refs"],
        "source_anchors": row["source_anchors"],
    }


def _finding_row(
    *,
    diagnostic_code: str,
    role: str,
    blocking: bool,
    address: Optional[str],
    date_range: List[Optional[str]],
    source_refs: List[str],
    phase: str,
    detail: Mapping[str, Any],
    timeline_evidence: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    row = {
        "diagnostic_code": diagnostic_code,
        "role": role,
        "blocking": blocking,
        "scope": {"address": address, "date_range": date_range},
        "source_refs": source_refs,
        "phase": phase,
        "detail": _plainify(detail, "finding.detail"),
    }
    if timeline_evidence is not None:
        row.update(timeline_evidence)
    row["finding_id"] = leaf_hash(D_FINDING_LEDGER + ".id", row)
    return row


def _residual_row(
    *,
    kind: str,
    diagnostic_code: str,
    role: str,
    blocking: bool,
    address: Optional[str],
    date_range: List[Optional[str]],
    source_text: str,
    rule_id: str,
    source_refs: List[str],
    finding_refs: List[str],
    profile_effect: Mapping[str, str],
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    if kind not in _RESIDUAL_KINDS:
        raise BundleSpecError(f"residual kind {kind!r} outside the §5.4 vocabulary")
    row: Dict[str, Any] = {
        "kind": kind,
        "diagnostic_code": diagnostic_code,
        "role": role,
        "blocking": blocking,
        "scope": {"address": address, "date_range": date_range},
        "source_text": source_text,
        "rule_id": rule_id,
        "source_refs": source_refs,
        "finding_refs": finding_refs,
        "profile_effect": dict(profile_effect),
    }
    if extra:
        row.update(extra)
    row["residual_id"] = leaf_hash(D_RESIDUAL_LEDGER + ".id", row)
    return row


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(canonical_json_bytes(row).decode("utf-8"))
            fh.write("\n")


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            obj,
            ensure_ascii=True,
            sort_keys=True,
            indent=1,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )


def compile_seam_row_runtime(
    statute_id: str, *, spec_version: ProvisionStateSpecVersion = SEAM_SPEC_VERSION,
) -> "ProvisionStateRuntime":
    """Compile the LIVE provision-state runtime the bundle's seam rows use.

    One canonical runtime waist: this is literally
    :func:`lawvm.provision_state.compile_provision_state_runtime` — the same
    compile the public seam service performs — so every temporal input the
    live seam consumes (timeline breaks derived from the replay findings +
    lineage, scheduled temporary-write windows, unresolved breaks, scheduler
    deltas, replay findings, the source locator provider) reaches a bundle
    row identically. Bundle tests monkeypatch this one name to graft
    synthetic timelines/breaks (mirroring ``run_engine_replay``); production
    never rebinds it.
    """
    from lawvm.provision_state import compile_provision_state_runtime

    return compile_provision_state_runtime(statute_id=statute_id, spec_version=spec_version)


def build_certificate_bundle(
    statute_id: str,
    out_dir: str | Path,
    *,
    granularity: str = DEFAULT_GRANULARITY,
    quiet: bool = True,
    graph_store_root: str | Path | None = None,
    provision_state_spec_version: ProvisionStateSpecVersion = SEAM_SPEC_VERSION,
) -> BundleWriteResult:
    """Write an EXPERIMENTAL certificate bundle for one Finnish statute.

    ``statute_id`` accepts canonical 'num/year' (482/2024) or engine
    'year/num' (2024/482). The bundle is a local schema-pressure fixture —
    see the module docstring for the §11.3 boundary.

    Emission registers the bundle as a taint-checkable build in the
    provenance graph store (``graph_store_root``, defaulting to
    ``$LAWVM_GRAPH_STORE_ROOT`` then ``data/fi/v1/provenance_graph``): a
    build node keyed by ``cert:lawvm.certificate.v{spec}:{certificate_root}``
    plus one consumed_by_build edge per consumed ProvenanceAssertion (currently the
    writer consumes none, so the record carries
    ``consumption_instrumented=True, consumed_subject_count=0``).  If the
    recorder fails, the emission fails — bundle files already on disk are
    NOT considered published (no BundleWriteResult is returned).
    """
    if granularity not in ("subsection", "section"):
        raise BundleSpecError(
            f"granularity {granularity!r} outside the experimental-writer boundary "
            "(certificate spec §11.3: subsection or section)"
        )
    if provision_state_spec_version not in (SEAM_SPEC_VERSION, DRAFT_SPEC_VERSION):
        raise BundleSpecError(f"unsupported provision-state version {provision_state_spec_version!r}")
    draft = provision_state_spec_version == DRAFT_SPEC_VERSION
    notes: List[str] = []
    canonical_id = _canonical_statute_id(statute_id)
    engine_id = _engine_statute_id(canonical_id)
    out_path = Path(out_dir)

    bundle = run_engine_replay(engine_id)
    draft_runtime = (
        compile_seam_row_runtime(canonical_id, spec_version=DRAFT_SPEC_VERSION) if draft else None
    )

    # --- time axis: ALL timeline boundary dates (certificate spec §2.1) ---
    from lawvm.finland.fixed_term_expiry import extract_fixed_term_bounds

    extraction = extract_fixed_term_bounds(statute_id=canonical_id, timelines=bundle.timelines)
    boundary_dates = set(bundle.change_dates)
    for bound in extraction.bounds:
        # Work-level fixed-term expires_on dates are real state boundaries (§2.1).
        if bound.expires_on:
            boundary_dates.add(bound.expires_on)
    if not boundary_dates:
        raise BundleSpecError(
            f"statute {canonical_id} has no committed boundary dates; cannot declare a "
            "closed_interval time_scope (§1)"
        )
    if draft_runtime is not None:
        first_date = min(boundary_dates)
        temporal_dates = _timeline_break_boundaries(draft_runtime.timeline_breaks)
        temporal_dates.update(
            day for delta in draft_runtime.temporal_schedule_deltas
            for day in (delta.interval.effective, delta.interval.expires)
        )
        boundary_dates.update(day for day in temporal_dates if day >= first_date)
    boundary = sorted(boundary_dates)
    time_scope = {"kind": "closed_interval", "from": boundary[0], "to": boundary[-1]}

    # Materialization custody: the 9999-12-31 replay carries the final-horizon
    # subject, not any earlier certificate boundary. Replay once per declared
    # boundary so the stage account and every checkpoint tree borrow the checked
    # inputs for that exact instant. The full-horizon bundle above remains the
    # source/trace owner for the whole closed interval.
    boundary_bundles: Dict[str, Any] = {}

    def _boundary_bundle(date: str) -> Any:
        cached = boundary_bundles.get(date)
        if cached is None:
            cached = run_engine_replay(engine_id, as_of=date)
            boundary_bundles[date] = cached
        return cached

    # --- sources: bundle ALL bytes locally (§11.3 boundary) ---
    from lawvm.finland.corpus import _get_corpus_store

    corpus = _get_corpus_store()
    source_statutes: Dict[str, str] = {engine_id: "enacted_text"}
    for op in bundle.lo_ops:
        src = op.source
        if src is not None and src.statute_id and _engine_statute_id(src.statute_id) != engine_id:
            source_statutes[_engine_statute_id(src.statute_id)] = "amending_text"

    source_blobs: Dict[str, bytes] = {}  # artifact_id -> raw bytes
    source_identities: List[Dict[str, Any]] = []
    artifact_id_by_engine_sid: Dict[str, str] = {}
    for sid in sorted(source_statutes):
        role = source_statutes[sid]
        # Read through the content-witnessed surface (WAIST #1): the witness's
        # sha256 DigestWitness over the ACTUAL bytes becomes the source identity's
        # raw_source_hash committed into source_bundle_root — so the witness flows
        # from the read into the dossier root, derived from the read and never
        # reconstructed from sid. This un-severs read_source_witness /
        # read_amendment_witness in the certificate path.
        witnessed = (
            corpus.read_source_witness(sid)
            if role == "enacted_text"
            else corpus.read_amendment_witness(sid)
        )
        if witnessed is None:
            raise BundleSpecError(
                f"source bytes for {sid} unavailable in local corpus; the experimental "
                "writer MUST bundle all source bytes (§11.3) — no URL-only references"
            )
        data, source_witness = witnessed
        if source_witness.digest is None:
            raise BundleSpecError(
                f"source witness for {sid} carries no content digest; the source "
                "identity must commit a content-addressed hash"
            )
        raw_hash = f"{source_witness.digest.digest_algorithm}:{source_witness.digest.digest}"
        aid = _artifact_id(sid)
        artifact_id_by_engine_sid[sid] = aid
        source_blobs[aid] = data
        year, num = sid.split("/")
        source_identities.append(
            {
                # §3.2 SourceArtifact identity object — identity metadata plus
                # the raw byte hash, never the byte hash alone.
                "source_artifact_id": aid,
                "jurisdiction": "fi",
                "work_kind": "normative_act",
                "source_role": role,
                "canonical_id": f"{num}/{year}",
                "locator": f"sources/{raw_hash.removeprefix('sha256:')}.bin",
                "raw_source_hash": raw_hash,
            }
        )
    source_identities.sort(key=lambda r: r["source_artifact_id"])
    source_leaves = [leaf_hash(D_SOURCE_ARTIFACT, identity) for identity in source_identities]
    source_bundle_root = set_root(D_SOURCE_BUNDLE, source_leaves)
    base_artifact_id = artifact_id_by_engine_sid[engine_id]

    # --- per-stage account subroots (StageResult endgame WAIST #9) ---
    # The FI token/source-unit stage is the first LIVE feeder: its
    # `StageResult[SourceSurfaceBundle]` coverage/residuals (the segmentation
    # partition) flow into the dossier as a per-stage account. Built from the
    # SAME enacted body bytes already bundled above (0-delta: no new read). Each
    # later StageResult-carried waist appends its row here.
    from lawvm.finland.legal_surface.bundle import build_surface_bundle_staged

    stage_account_rows: List[Dict[str, Any]] = []
    surface_stage = build_surface_bundle_staged(
        source_blobs[base_artifact_id], canonical_id
    )
    stage_account_rows.append(
        build_stage_account_row("fi.legal_surface.source_unit", surface_stage)
    )

    # The FI timeline/materialization stage (StageResult endgame WAIST #8): the
    # PIT materialization coverage account that the plain `materialize_pit` path
    # used to DISCARD. The FI replay carries it on `ReplayProducts` as a typed
    # `StageResult[IRStatute]`; we route it into the dossier as a per-stage
    # account here, and `verify_bundle` BRANCHES on its `coverage.violation` so a
    # degraded/violating materialization makes a CLEAN certificate impossible.
    materialization_stage = _fi_materialization_stage(
        _boundary_bundle(boundary[-1]), boundary[-1], ReplayMaterializationCache()
    )
    stage_account_rows.append(
        build_stage_account_row(STAGE_TIMELINE_MATERIALIZATION, materialization_stage)
    )
    # The cert claims totality over a fully-materialized work; a materialization
    # whose coverage carries an unowned-signal violation cannot be silently
    # certified clean (the §LEDGER "incompleteness blocks a clean claim").
    _require_clean_materialization_stage(materialization_stage)

    # --- StageResult endgame Wave-5: route the remaining 6 per-stage
    # accounts so EVERY pipeline stage emits a checkable certificate root (the (D)
    # deliverable). All additive read-offs of accounts the value path already
    # produces; each lands in the UNCONDITIONAL `_verify_stage_accounts` recompute
    # (checkable on the BLOCKED 482/2024). 0-delta on the flat roots — only
    # `stage_accounts_root` gains members (the #2/#8 precedent).

    # #1 source identity — coverage over the witnessed reads already in hand.
    source_identity_stage = _fi_source_identity_stage(source_identities)
    stage_account_rows.append(
        build_stage_account_row(STAGE_SOURCE_IDENTITY, source_identity_stage)
    )

    # #3 structure write-footprint (SEAM B) — the type-carried per-op structural
    # account aggregated on ReplayProducts (apply already owns the divergence
    # Finding verdict; this is the additive checkable attribution).
    structural_stage = bundle.result.products.structural_stage
    if structural_stage is None:
        raise BundleSpecError(
            "FI replay carried no structural write-footprint StageResult "
            f"(ReplayProducts.structural_stage) for {engine_id}; the #3 account "
            "cannot be routed into the dossier"
        )
    stage_account_rows.append(
        build_stage_account_row(STAGE_STRUCTURE_WRITE_FOOTPRINT, structural_stage)
    )

    # #4 source-syntax forest (SEAM A) — the token-partition forest account over
    # the #2 bundle units (the same forest `_gate_forest_coverage` builds).
    source_syntax_stage = _fi_source_syntax_stage(surface_stage.value)
    stage_account_rows.append(
        build_stage_account_row(STAGE_SOURCE_SYNTAX_FOREST, source_syntax_stage)
    )

    # #5 legal-surface graph (SEAM A) — the surface-node partition from the enacted
    # body bytes. Its BLOCKING residual (a broken ref) contributes to the cert
    # status below (PART 2 status-contribution, reachable — NOT a clean-gated
    # firewall).
    surface_graph_stage = _fi_legal_surface_graph_stage(
        source_blobs[base_artifact_id], engine_id
    )
    stage_account_rows.append(
        build_stage_account_row(STAGE_LEGAL_SURFACE_GRAPH, surface_graph_stage)
    )

    # #6 canonical-op compile (SEAM B) — the per-amendment compile partition
    # aggregated on ReplayProducts (the decline VERDICT rides the existing #6
    # residual/finding channel; this is the additive checkable account).
    canonical_op_stage = bundle.result.products.canonical_op_stage
    if canonical_op_stage is None:
        raise BundleSpecError(
            "FI replay carried no canonical-op compile StageResult "
            f"(ReplayProducts.canonical_op_stage) for {engine_id}; the #6 account "
            "cannot be routed into the dossier"
        )
    stage_account_rows.append(
        build_stage_account_row(STAGE_CANONICAL_OP_COMPILE, canonical_op_stage)
    )

    # #10 projection interlinks + overlays (SEAM A, ORCH-5: both). A
    # silently-dropped universe member rides as a BLOCKING projection_residual; that
    # residual contributes to the cert status below (PART 2).
    from lawvm.tools.export_fi_interlinks import (
        _project_interlinks_for_statute,
        _project_overlays_for_statute,
    )

    projection_interlinks_stage = _fi_projection_stage(
        _project_interlinks_for_statute, engine_id, corpus
    )
    stage_account_rows.append(
        build_stage_account_row(STAGE_PROJECTION_INTERLINKS, projection_interlinks_stage)
    )
    projection_overlays_stage = _fi_projection_stage(
        _project_overlays_for_statute, engine_id, corpus
    )
    stage_account_rows.append(
        build_stage_account_row(STAGE_PROJECTION_OVERLAYS, projection_overlays_stage)
    )

    # PART 2 (ORCH-2): the #5/#10 BLOCKING residuals contribute to the residue
    # `compute_certificate_status` reads so a broken-ref / dropped-universe-member
    # UNCONDITIONALLY forces blocked (genuine (C), reachable). 0 on the green corpus.
    status_contributing_stages: List[Tuple[str, "StageResult[Any]"]] = [
        (STAGE_LEGAL_SURFACE_GRAPH, surface_graph_stage),
        (STAGE_PROJECTION_INTERLINKS, projection_interlinks_stage),
        (STAGE_PROJECTION_OVERLAYS, projection_overlays_stage),
    ]
    extra_blocking_residual_count = _stage_blocking_residual_count(
        status_contributing_stages
    )

    # EV-03 (residual-ledger monotonicity): assert no residual COUNTED in a stage's
    # coverage violation class silently vanished from that stage's committed residual
    # ledger (the §0 conservation law over the per-stage account fold). The existing
    # `_verify_stage_accounts` recompute proves the rows hash to their subroots; this
    # is the orthogonal conservation check the arithmetic/hash checks do NOT cover.
    # On the green corpus every stage carries violation==0 → silent (0-delta). A real
    # non-monotone account is a producer defect, never a corpus fact, so it fails
    # loud here rather than silently certifying a dropped-residual ledger.
    _require_monotone_stage_residual_ledger(stage_account_rows)

    # EV-07 (self-evidencing diagnostic totality): every source-text-failure residual
    # the per-stage accounts committed (unowned_violation / typed_residual) MUST embed
    # its verbatim offending snippet — never an opaque, snippet-less diagnostic about
    # unhandled source text. On the green corpus the forest/surface producers set the
    # text by construction → silent (0-delta).
    _require_self_evidencing_stage_residuals(stage_account_rows)

    stage_accounts_root_value = stage_accounts_root(stage_account_rows)

    # --- apply-outcome CONSISTENCY evidence (StageResult endgame WAIST #7) ---
    # The per-replay apply-outcome consistency: assessed from the landed receipts +
    # findings this dossier already consumes (authority containment S0 — EVIDENCE,
    # never authority). Routed into the dossier as an additive subroot (0-delta: a
    # CONSISTENT replay yields a value-stable single leaf that never folds into the
    # flat roots). The clean-claim gate lives just below, after `certificate_status`
    # is computed.
    apply_outcome_consistency = _fi_apply_outcome_consistency(bundle)
    apply_outcome_consistency_row_value = apply_outcome_consistency_row(
        apply_outcome_consistency
    )
    apply_outcome_consistency_root_value = apply_outcome_consistency_root(
        apply_outcome_consistency
    )

    # --- trace: covering-state evolution per boundary date (§10 carve-out) ---
    ops_by_date = _index_ops_by_date(bundle.lo_ops)
    expiry_ops_by_date = _index_ops_by_expiry_date(bundle.lo_ops)

    # --- byte-level source anchor verification (trace spec §5.1/§7) ---
    # Promote genuine source anchors carried by landed receipts onto the
    # transition rows. The anchor is RE-VERIFIED against the bundle's own source
    # bytes before it is certified: a certified anchor must satisfy
    # source_blobs[aid][off:off+len] == quote bytes AND match the recorded
    # quote_hash. Any anchor that fails this independent re-derivation (e.g. the
    # receipt anchored a corrigendum-corrected byte stream that differs from the
    # bundled raw source) is dropped — the transition then keeps its fail-loud
    # SOURCE_ANCHOR_UNAVAILABLE residual. Anchors are never fabricated and never
    # trusted blindly.
    #
    # Helper is hoisted before the typed-producer pre-pass and the state-diff
    # loop because BOTH consume it (the typed producer trusts the receipt's
    # anchor; the certificate writer independently re-verifies it before
    # certifying). `anchored_refs` records the (transition_id, source_ref)
    # pairs that earned a certified anchor so the §7 residual loop can suppress
    # only those.
    #
    # The join is on the SOURCE ARTIFACT, not on op_id: a receipt's anchor names
    # the amendment clause (source_artifact_id) whose verbatim source bytes
    # drove the write. Receipt op_ids and the engine's lo_op op_ids live in
    # different id spaces (the receipt boundary mints its own), so an op_id join
    # would never fire. Anchoring a transition to its driving source artifact is
    # the sound relation: the certified anchor is that artifact's clause
    # provenance, and the transition declares that artifact in ``source_refs``.
    def _verified_anchor_json(anchor: "SourceAnchor", artifact_id: str) -> Optional[Dict[str, Any]]:
        blob = source_blobs.get(artifact_id)
        if blob is None:
            return None
        end = anchor.byte_offset + anchor.byte_len
        if end > len(blob):
            return None
        quoted = blob[anchor.byte_offset:end]
        if "sha256:" + hashlib.sha256(quoted).hexdigest() != anchor.quote_hash:
            return None
        return anchor.as_jsonable()

    # One verified anchor per source artifact, keyed by bundle artifact_id.
    verified_anchor_by_artifact: Dict[str, Dict[str, Any]] = {}
    for _receipt in bundle.result.write_receipts:
        anchor = _receipt.source_anchor
        if anchor is None:
            continue
        artifact_id = artifact_id_by_engine_sid.get(
            _engine_statute_id(anchor.source_artifact_id)
        )
        if artifact_id is None or artifact_id in verified_anchor_by_artifact:
            continue
        verified = _verified_anchor_json(anchor, artifact_id)
        if verified is None:
            continue
        verified_anchor_by_artifact[artifact_id] = verified

    # Per-source-statute effective-date lookup for the typed-producer pre-pass.
    # Built from lo_ops: each lo_op's source carries `statute_id` plus
    # `effective` or `enacted`. Used to attribute a typed transition to the
    # same boundary date the state-diff loop would attribute it to (the date
    # that op takes effect). Keyed on the engine-statute id so the lookup below
    # matches anchor.source_artifact_id (which is the canonical statute id)
    # after the same normalizer.
    _trace_lookups = _lo_op_trace_lookups(bundle.lo_ops, artifact_id_by_engine_sid)
    eff_date_by_sid = _trace_lookups.eff_date_by_sid
    eff_date_by_op_id = _trace_lookups.eff_date_by_op_id
    source_artifact_by_op_id = _trace_lookups.source_artifact_by_op_id

    # --- covering-state snapshots per boundary date (shared by typed + diff) ---
    prev_state: Dict[str, str] = {}
    states_by_date: Dict[str, Dict[str, str]] = {}
    prev_states_by_date: Dict[str, Dict[str, str]] = {}
    blobs: Dict[str, Dict[str, Any]] = {}
    checkpoint_rows: List[Dict[str, Any]] = []
    for date in boundary:
        prev_states_by_date[date] = dict(prev_state)
        tree = materialize_oracle_tree(
            _boundary_bundle(date), date, ReplayMaterializationCache()
        )
        units = admitted_covering_units(tree, "", granularity)
        cur_state: Dict[str, str] = {}
        cur_order: List[str] = []
        for addr, node in units:
            h = structural_subtree_hash(node)
            cur_state[addr] = h
            cur_order.append(addr)
            if h not in blobs:
                blobs[h] = node.to_jsonable_dict()
        states_by_date[date] = dict(cur_state)

        from lawvm.tools.export_transition_graph import reproducible_tree_hash

        tree_hash = reproducible_tree_hash(list(cur_state.items()))
        checkpoint_rows.append(
            {
                "date": date,
                "address_prefix": "",
                "tree_hash": "sha256:" + tree_hash,
                "active_unit_count": len(cur_state),
            }
        )
        prev_state = cur_state

    # --- typed producer pre-pass (§1.12 no representation regression) ----------
    # Per AGENTS.md §1.12 + notes/CERTIFICATE_SCHEMA_V0.md §5.1 + the
    # _MUST_TRANSITION_FROM_RECEIPT (PIPE-MUST-10) clause in core/must_trace.py:
    # the typed WriteReceipt→CertifiedTreeTransition producer
    # (lawvm.core.certified_transition.certified_tree_transitions_from_receipt)
    # is the canonical transition source for receipts that carry a byte-level
    # ``source_anchor`` (the producer's ``source_anchors`` parameter carries
    # the verified anchor directly into the certified core — no state-diff
    # reach-back).
    #
    # Receipts lacking ``source_anchor`` still project through the typed producer
    # when their landed footprint hashes align with covering-state at the
    # driving op's boundary date (empty ``source_anchors``; fail-loud
    # SOURCE_ANCHOR_UNAVAILABLE residuals remain honest). State-diff below
    # retains first materialization, temporary-act lapse, granularity mismatch,
    # and hash-mismatch cases. The typed producer is authoritative for every
    # (eff_date, target_address) pair it owns; the state-diff loop SKIPS those
    # pairs so canonical typed rows are not double-emitted.
    #
    # Anchors are joined on the SOURCE ARTIFACT, not on op_id (per the
    # overlay-step contract above). The same verified_anchor_by_artifact map
    # is reused: the typed producer trusts the receipt's anchor only after the
    # certificate writer has INDEPENDENTLY re-verified it against the bundle's
    # source bytes (the §1.12 promotion boundary for raw source bytes). A
    # receipt whose anchor does not re-verify falls back to state-diff below —
    # its fail-loud SOURCE_ANCHOR_UNAVAILABLE residual then fires.
    #
    # Placeholder sequences here (``_typed_seq``) are REASSIGNED post-merge
    # below so typed + state-diff transitions share a date-ascending global
    # sequence (the verifier requires effective_date non-decreasing in
    # sequence order). ``typed_anchor_refs`` remembers the (row_idx,
    # artifact_id) for each typed transition so anchored_refs can be
    # re-keyed under the post-sort transition_id after the merge.
    typed_transition_rows: List[Dict[str, Any]] = []
    typed_owned_pairs: set[Tuple[str, str]] = set()
    typed_anchor_refs: List[Tuple[int, str]] = []
    _typed_seq = 0
    for _receipt in bundle.result.write_receipts:
        anchor = _receipt.source_anchor
        verified_anchor: Optional[Dict[str, Any]] = None
        artifact_id: Optional[str] = None
        eff_date: Optional[str] = None
        footprint_only = False
        if anchor is not None:
            artifact_id = artifact_id_by_engine_sid.get(
                _engine_statute_id(anchor.source_artifact_id)
            )
            if artifact_id is None:
                continue  # source not bundled — fall back to state-diff
            verified_anchor = verified_anchor_by_artifact.get(artifact_id)
            if verified_anchor is None:
                continue  # anchor did not verify against bundled bytes — fail-loud residual
            eff_date = eff_date_by_sid.get(_engine_statute_id(anchor.source_artifact_id))
            if not eff_date:
                continue  # no source-statute effective date — fall back to state-diff
        else:
            footprint_only = True
            eff_date = eff_date_by_op_id.get(_receipt.op_id)
            if not eff_date or eff_date not in prev_states_by_date:
                continue
            artifact_id = source_artifact_by_op_id.get(_receipt.op_id)
            if artifact_id is None:
                continue
        source_anchors_arg: tuple[Dict[str, Any], ...] = (
            (verified_anchor,) if verified_anchor is not None else ()
        )
        try:
            typed_rows = certified_tree_transitions_from_receipt(
                _receipt,
                effective_date=eff_date,
                sequence_start=_typed_seq + 1,
                source_refs=(artifact_id,),
                source_anchors=source_anchors_arg,
            )
        except ValueError:
            # Receipt's hashes not transition-projectable (e.g. declared
            # footprint but pre==post hash, or hash coverage mismatch). Fall
            # back to state-diff for this receipt's footprint — fail-loud
            # residual will fire.
            continue
        prev_at_date = prev_states_by_date.get(eff_date, {})
        cur_at_date = states_by_date.get(eff_date, {})
        for _typed in typed_rows:
            _typed_seq = _typed.sequence
            # Normalize the typed producer's target_address to match the
            # state-diff / materialized-state address space: the receipt's
            # declared footprint path carries the IR's body-root `hcontainer
            # ""` wrapper step (an FI XML IR structural wrapping node), and
            # the typed producer stringifies that path verbatim into the
            # address (e.g. ``hcontainer:/section:7``). The state-diff loop's
            # ``covering_units`` emits the same nodes WITHOUT the wrapper
            # prefix (e.g. ``section:7``). Without alignment, the typed
            # transition's target_address would never collide with state-
            # diff's, the ``typed_owned_pairs`` skip would never fire, and
            # the verifier would fold typed at ``hcontainer:/section:7``
            # against an empty state (pre_hash mismatch). Stripping the body-
            # root prefix is the existing normalization
            # ``_receipt_footprint_addresses`` already applies to receipt
            # footprints; the typed producer inherits the same alignment so
            # cross_check_transitions_against_receipts (which uses
            # ``_receipt_footprint_addresses``) compares apples to apples.
            target_address = _typed.target_address
            if target_address.startswith(_RECEIPT_BODY_ROOT_PREFIX):
                target_address = target_address[len(_RECEIPT_BODY_ROOT_PREFIX):]
            # Granularity guard: a typed transition whose declared footprint
            # is at a COARSER level than the bundle's covering units (e.g.
            # a section-level receipt at subsection granularity) cannot align
            # with the verifier's folded state — emitting it would fire a
            # pre_hash mismatch. Fall back to state-diff for those receipts
            # (the §1.12 reach-back exception); the receipt's anchor is
            # re-applied to the state-diff transition by the overlay step
            # below when the receipt's source artifact matches a transition
            # source_ref.
            if not _target_address_at_granularity(target_address, granularity):
                continue
            if footprint_only:
                if (
                    prev_at_date.get(target_address, "") == ""
                    and cur_at_date.get(target_address, "") != ""
                ):
                    # First materialization stays on the state-diff path.
                    continue
                if not _receipt_footprint_hashes_align_with_covering_state(
                    _receipt,
                    target_address,
                    prev_at_date,
                    cur_at_date,
                ):
                    continue
            typed_owned_pairs.add((eff_date, target_address))
            _row = _typed.to_jsonable_dict()
            _row["target_address"] = target_address
            # Display annotations (NOT hashed; same shape as state-diff rows
            # below for downstream-consumer symmetry).
            _row.update(
                {
                    "legal_op_kind": "",
                    "legal_op_summary": "",
                    "preparatory_refs": [],
                    "expires_date": "",
                    "flags": {"typed_producer": True},
                }
            )
            if verified_anchor is not None:
                typed_anchor_refs.append((len(typed_transition_rows), artifact_id))
            typed_transition_rows.append(_row)

    # --- state-diff derivation (§1.12 reach-back EXCEPTION) -------------------
    # Canonical for first-materialization rows (pre == ""), temporary-act lapse
    # restoration (flags.temporary_expiry), granularity/hash mismatch, and any
    # receipt footprint the typed producer above declined. This loop SKIPS any
    # (eff_date, target_address) pair already owned by a typed transition.
    #
    # Placeholder sequences here (``_state_seq``) are REASSIGNED post-merge
    # below; ``op_transitions`` is keyed by these placeholder ids and rebuilt
    # at the same point so cross_check_transitions_against_receipts (which
    # reads ``op_transitions``) sees the final ids.
    state_diff_transition_rows: List[Dict[str, Any]] = []
    op_transitions: Dict[str, List[str]] = {}
    _state_seq = 0
    for date in boundary:
        cur_state = states_by_date[date]
        prev_state_at = prev_states_by_date[date]
        cur_order = list(cur_state.keys())

        ops_on_date = ops_by_date.get(date, [])
        expiring_on_date = expiry_ops_by_date.get(date, [])
        all_addrs = list(dict.fromkeys(list(prev_state_at.keys()) + cur_order))
        for addr in all_addrs:
            if (date, addr) in typed_owned_pairs:
                # Owned by the typed producer (§1.12 no reach-back): the typed
                # transition row above is canonical for this (date, addr);
                # skip the state-diff derivation so it is not double-emitted.
                continue
            pre = prev_state_at.get(addr, "")
            post = cur_state.get(addr, "")
            if pre == post:
                continue
            _state_seq += 1
            action = "delete_subtree" if post == "" else "set_subtree"
            transition_id = f"t{_state_seq:06d}:{date}:{addr}"

            ops = _ops_for_covering(ops_on_date, addr)
            expiring = _ops_for_covering(expiring_on_date, addr)
            ref_sids: set[str] = set()
            for op in ops + expiring:
                src = op.source
                if src is not None and src.statute_id:
                    ref_sids.add(_engine_statute_id(src.statute_id))
            if pre == "":
                # First materialization carries the enacted base text; the
                # base statute is a driving instrument of the observed state.
                ref_sids.add(engine_id)
            source_refs = sorted(
                artifact_id_by_engine_sid[sid] for sid in ref_sids if sid in artifact_id_by_engine_sid
            )
            dropped = sorted(sid for sid in ref_sids if sid not in artifact_id_by_engine_sid)
            if dropped:
                raise BundleSpecError(
                    f"transition {transition_id} driven by unbundled source(s) {dropped}; "
                    "all source bytes must be bundled (§11.3)"
                )

            kind_set = {str(o.action) for o in ops}
            summaries = [_legal_op_summary(o) for o in ops[:3]]
            if expiring:
                kind_set.add("expiry")
                summaries.extend(f"expiry of {_legal_op_summary(o)}" for o in expiring[:3])
            flags: Dict[str, Any] = {}
            if post == "":
                flags["removed"] = True
            if pre == "" and post != "":
                flags["created"] = True
            if expiring and not ops:
                flags["temporary_expiry"] = True

            row = {
                # certified core (trace spec §5.1)
                "transition_id": transition_id,
                "sequence": _state_seq,
                "effective_date": date,
                "action": action,
                "target_address": addr,
                "pre_hash": ("sha256:" + pre) if pre else "",
                "post_hash": ("sha256:" + post) if post else "",
                "payload_hash": ("sha256:" + post) if post else "",
                "source_refs": source_refs,
                # Experimental writer: state-diff-derived transitions carry no
                # byte anchors by construction; every source_ref gets a
                # kind=source_anchor_unavailable residual (trace spec §7)
                # UNLESS the overlay step below finds a verified anchor for
                # one of this row's source_refs (legacy anchored receipt that
                # fell through the typed-producer pre-pass).
                "source_anchors": [],
                # display annotation (NOT hashed)
                "legal_op_kind": ",".join(sorted(kind_set)),
                "legal_op_summary": " | ".join(summaries[:4]),
                "preparatory_refs": [],
                "expires_date": "",
                "flags": flags,
            }
            state_diff_transition_rows.append(row)
            for op in ops + expiring:
                op_transitions.setdefault(op.op_id, []).append(transition_id)

    # --- merge: typed + state-diff in date-ascending global sequence ----------
    # The verifier (verify_bundle TRACE-MUST) requires every transition's
    # sequence to be strictly increasing AND its effective_date to be
    # non-decreasing in sequence order. Concatenating typed-then-state-diff
    # would break that (a typed transition dated D2 > state-diff's first date
    # D1 emits a decreasing date transition). Instead merge them with a stable
    # sort on (effective_date, target_address) so the global sequence is
    # date-ascending regardless of producer order; state-diff rows for the
    # same (date, addr) are skipped above so no duplicate emerges. Ties on
    # (date, addr) are impossible by construction (typed pairs are skipped in
    # state-diff), so the typed_producer sort-sub-key is the row producer's
    # disambiguator only.
    transition_rows: List[Dict[str, Any]] = typed_transition_rows + state_diff_transition_rows
    transition_rows.sort(
        key=lambda r: (
            r["effective_date"],
            r["target_address"],
            0 if r.get("flags", {}).get("typed_producer") else 1,
        )
    )

    # Reassign sequence + transition_id; re-key op_transitions and
    # anchored_refs under the final ids.
    seq = 0
    old_to_new_transition_ids: Dict[str, str] = {}
    for row in transition_rows:
        seq += 1
        old_id = row["transition_id"]
        new_id = f"t{seq:06d}:{row['effective_date']}:{row['target_address']}"
        row["sequence"] = seq
        row["transition_id"] = new_id
        if old_id != new_id:
            old_to_new_transition_ids[old_id] = new_id
    new_op_transitions: Dict[str, List[str]] = {}
    for op_id, transition_ids in op_transitions.items():
        new_op_transitions[op_id] = [
            old_to_new_transition_ids.get(tid, tid) for tid in transition_ids
        ]
    op_transitions.clear()
    op_transitions.update(new_op_transitions)
    anchored_refs: set[Tuple[str, str]] = set()
    for row_idx, artifact_id in typed_anchor_refs:
        new_id = typed_transition_rows[row_idx]["transition_id"]
        anchored_refs.add((new_id, artifact_id))

    # --- byte-level source anchor overlay for FALLBACK state-diff transitions --
    # The typed producer pre-pass already certified anchors on typed_transition
    # rows (and populated anchored_refs above to suppress their fail-loud
    # residual). For the REMAINING state-diff transition rows whose source_refs
    # were verified above, overlay the verified anchor on the row's source_
    # anchors — same §1.12 reach-back as before, retained for the legacy/
    # fallback surface ONLY and skipped for rows already produced by the typed
    # producer (flags.typed_producer).
    for row in transition_rows:
        if row.get("flags", {}).get("typed_producer"):
            continue  # typed producer is canonical; no reach-back overlay
        transition_id = row["transition_id"]
        anchors_for_row: Dict[str, Dict[str, Any]] = {}
        for ref in row["source_refs"]:
            verified = verified_anchor_by_artifact.get(ref)
            if verified is None:
                continue
            anchors_for_row[ref] = verified
            anchored_refs.add((transition_id, ref))
        if anchors_for_row:
            row["source_anchors"] = [anchors_for_row[aid] for aid in sorted(anchors_for_row)]

    transition_leaves = [leaf_hash(D_TRANSITION, _certified_core(r)) for r in transition_rows]
    certified_tree_transition_root = list_root(D_TRACE, transition_leaves)

    blob_rows = [
        {"content_hash": "sha256:" + h, "content_json": blobs[h]} for h in sorted(blobs)
    ]
    content_blobs_root = set_root(
        D_CONTENT_BLOBS, [leaf_hash(D_CONTENT_BLOB, row) for row in blob_rows]
    )

    base_tree = {
        # Trace spec §3: the Finland exporter family starts from an EMPTY
        # covering state; the first change date's transitions establish it.
        "schema": D_BASE_TREE,
        "work_id": f"fi:act:{canonical_id}",
        "jurisdiction": "fi",
        "slice_prefix": "",
        "granularity": granularity,
        "units": [],
    }
    base_tree_root = leaf_hash(D_BASE_TREE, base_tree)
    materialization_root = list_root(
        D_MATERIALIZATION, [leaf_hash(D_STATE_ROOT, row) for row in checkpoint_rows]
    )
    change_dates_root = set_root(D_CHANGE_DATES, boundary)

    # --- policy manifests (§3.5) ---
    from lawvm.core.compile_metadata import compute_strict_profile_fingerprint
    from lawvm.finland.strict_profile import default_finland_strict_profile

    engine_profile = default_finland_strict_profile()
    profile_fields = {
        f.name: getattr(engine_profile, f.name) for f in dataclasses.fields(engine_profile)
    }
    profile_manifest = {
        "schema": D_STRICT_PROFILE,
        "profile_id": PROFILE_ID,
        "engine_profile": profile_fields,
        "engine_profile_fingerprint": "sha256:" + compute_strict_profile_fingerprint(engine_profile),
    }
    profile_hash = leaf_hash(D_STRICT_PROFILE, profile_manifest)

    # SPEC-NOTE §3.5: the engine has no reified interpretation-policy object
    # for lawvm.fi.default.v1 (only an unused fingerprint hook) — an explicit
    # checker-v0 non-goal. The manifest pins the interpretation parameters
    # this bundle was emitted under (the §3.5 policy-manifest minimum).
    policy_manifest = {
        "schema": D_INTERPRETATION_POLICY,
        "policy_id": POLICY_ID,
        "parameters": {
            "jurisdiction": "fi",
            "query_type": "governing",
            "granularity": granularity,
            "synthesize_repeal_placeholders": True,
            "fixed_term_statute_bounds": "default_on",
            "selection": "overlay_rail_over_background; latest (effective, enacted) within rail",
        },
    }
    policy_hash = leaf_hash(D_INTERPRETATION_POLICY, policy_manifest)

    seam_spec_hash = _seam_spec_hash(provision_state_spec_version)
    projection_specs_manifest = {
        "schema": D_PROJECTION_SPECS,
        "projections": {
            "seam": {
                "schema": SEAM_SCHEMA,
                "spec_version": provision_state_spec_version,
                "spec_hash": seam_spec_hash,
                # §3.4/§3.5: pinned run-provenance exclusion list for the
                # projection-hash input.
                "hash_excluded_members": list(SEAM_HASH_EXCLUDED_MEMBERS),
            }
        },
    }
    projection_specs_hash = leaf_hash(D_PROJECTION_SPECS, projection_specs_manifest)

    # BOOT-01: the canonical engine-derived disposition matrix is the single
    # authority for blocks/qualifies/permits. The registry rows AND the residual
    # profile_effect copies both derive from it (item B); the residual stamp uses
    # `disposition_by_code` which reads the MATRIX, not the registry rows.
    disposition_matrix = build_disposition_matrix(profile_fields)
    disposition_matrix_hash = disposition_matrix_root(disposition_matrix)
    registry_rows = build_diagnostic_registry_rows(profile_fields)
    diagnostic_registry_manifest = {"schema": D_DIAGNOSTIC_REGISTRY, "rows": registry_rows}
    diagnostic_registry_hash = leaf_hash(D_DIAGNOSTIC_REGISTRY, diagnostic_registry_manifest)
    registered_codes = frozenset(r["code"] for r in registry_rows)
    disposition_by_code = {code: cells[PROFILE_ID] for code, cells in disposition_matrix.items()}

    # BOOT-01 (Pro §2/§8 item A): bind every policy input the certification fold
    # depends on by content root into one policy-bindings object, whose root is
    # committed in the certificate root set. A forged registry/profile/disposition
    # matrix changes a bound root -> policy_bindings_root -> certificate_root.
    policy_bindings_manifest = build_policy_bindings(
        diagnostic_registry_root=diagnostic_registry_hash,
        profile_manifest_root=profile_hash,
        disposition_matrix_root=disposition_matrix_hash,
        # The interpretation-policy manifest is the operative source/selection
        # policy this bundle was emitted under (real committed object).
        source_policy_root=policy_hash,
        # Absent-with-reason (DUAL-01): no reified selection-profile object
        # distinct from the interpretation policy — see build_policy_bindings.
        selection_profile_root=None,
    )
    policy_bindings_hash = policy_bindings_root(policy_bindings_manifest)

    checker_contract = {"checker_version": CHECKER_VERSION, "hash_profile": HASH_PROFILE}
    checker_contract_manifest = {"schema": D_CHECKER_CONTRACT, **checker_contract}
    checker_contract_hash = leaf_hash(D_CHECKER_CONTRACT, checker_contract_manifest)

    # --- findings ledger (§5.7) ---
    lineage_dated_breaks = {
        dataclasses.replace(item, effective=""): item.effective
        for item in (draft_runtime.timeline_breaks if draft_runtime is not None else ())
        if item.scope != "window" and item.diagnostic_code != _TIMELINE_OCCUPANCY_VIOLATION_CODE
    }
    scheduled_windows = {
        occupancy_observation_key(
            item.interval.target_address, item.interval.source_work_id, item.interval.op_id,
        ): item.to_wire(include_identity=True)
        for item in (draft_runtime.temporal_schedule_deltas if draft_runtime is not None else ())
    }
    finding_rows: List[Dict[str, Any]] = []
    seen_finding_ids: set[str] = set()
    full_range: List[Optional[str]] = [time_scope["from"], time_scope["to"]]

    def _add_finding(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if row["finding_id"] in seen_finding_ids:
            # Identical rows collapse under set semantics (§3.1.1 forbids
            # duplicate leaves).
            return None
        seen_finding_ids.add(row["finding_id"])
        finding_rows.append(row)
        return row

    finding_for_residual: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for finding in bundle.result.findings:
        if finding.kind not in registered_codes:
            raise BundleSpecError(
                f"replay finding kind {finding.kind!r} not in the pinned diagnostic registry"
            )
        src_refs = []
        if finding.source_statute:
            sid = _engine_statute_id(finding.source_statute)
            if sid in artifact_id_by_engine_sid:
                src_refs = [artifact_id_by_engine_sid[sid]]
        timeline_evidence = None
        detail = finding.detail
        if not draft and finding.kind == _TIMELINE_OCCUPANCY_VIOLATION_CODE:
            detail = {
                key: value for key, value in detail.items()
                if key not in {"incoming_source_statute", "incoming_effective"}
            }
        timeline_break = (
            timeline_break_from_finding(finding.kind, finding.source_statute, detail) if draft else None
        )
        if timeline_break is not None:
            timeline_evidence = {"timeline_source_work_id": timeline_break.amendment_id}
            if timeline_break.scope == "window":
                key = occupancy_observation_key(
                    timeline_break.target_address, timeline_break.amendment_id, timeline_break.op_id,
                )
                schedule = scheduled_windows.get(key) if key is not None else None
                if schedule is not None:
                    if not _schedule_matches_window(schedule, timeline_break):
                        raise BundleSpecError("live schedule cannot bind to the exact draft window finding")
                    timeline_evidence["timeline_schedule_delta"] = schedule
            elif timeline_break.diagnostic_code != _TIMELINE_OCCUPANCY_VIOLATION_CODE:
                if timeline_break not in lineage_dated_breaks:
                    raise BundleSpecError("timeline finding is absent from the live dated source population")
                timeline_evidence["timeline_lineage_effective"] = lineage_dated_breaks[timeline_break]
        row = _finding_row(
            diagnostic_code=finding.kind,
            role=finding.role,
            blocking=bool(finding.blocking),
            address=None,
            date_range=list(full_range),
            source_refs=src_refs,
            phase=finding.stage,
            detail=detail,
            timeline_evidence=timeline_evidence,
        )
        added = _add_finding(row)
        if added is not None and finding.blocking:
            finding_for_residual.append((added, dict(finding.detail)))

    for diagnostic in extraction.diagnostics:
        spec = FINDING_REGISTRY.get(diagnostic.code)
        if spec is None:
            raise BundleSpecError(
                f"fixed-term diagnostic code {diagnostic.code!r} not in the engine registry"
            )
        blocking = spec.role == "obligation" and spec.default_enforcement in ("hard_fail", "strict_fail")
        row = _finding_row(
            diagnostic_code=diagnostic.code,
            role="obligation" if spec.role == "obligation" else "observation",
            blocking=blocking,
            address=diagnostic.address or None,
            date_range=[diagnostic.effective or time_scope["from"], None],
            source_refs=[base_artifact_id],
            phase="fixed_term_expiry",
            detail={"detail": diagnostic.detail, "clause_text": diagnostic.clause_text},
        )
        added = _add_finding(row)
        if added is not None and blocking:
            finding_for_residual.append(
                (added, {"source_text": diagnostic.clause_text, "message": diagnostic.detail})
            )

    # --- receipt consistency cross-check (diff-vs-receipt divergence) ---
    # Assert the certificate's covering-state transitions agree with the
    # landed WriteReceipts carried up on the ReplayResult. Divergences become
    # NON-BLOCKING observations; legitimate zero-receipt transitions are noted,
    # never flagged, so a consistent replay leaves every committed root
    # unchanged.
    receipt_divergences, receipt_notes = cross_check_transitions_against_receipts(
        transition_rows=transition_rows,
        op_transitions=op_transitions,
        write_receipts=bundle.result.write_receipts,
    )
    notes.extend(receipt_notes)
    for divergence in receipt_divergences:
        _add_finding(
            _finding_row(
                diagnostic_code=RECEIPT_TRANSITION_DIVERGENCE_CODE,
                role="observation",
                blocking=False,
                address=divergence["target_address"],
                date_range=[divergence["effective_date"], None],
                source_refs=[],
                phase="receipt_cross_check",
                detail=divergence,
            )
        )

    # --- residual ledger (§5.4, §5.6) ---
    residual_rows: List[Dict[str, Any]] = []
    seen_residual_ids: set[str] = set()

    def _add_residual(row: Dict[str, Any]) -> None:
        if row["residual_id"] in seen_residual_ids:
            return
        seen_residual_ids.add(row["residual_id"])
        residual_rows.append(row)

    for finding_row, detail in finding_for_residual:
        code = finding_row["diagnostic_code"]
        derived = disposition_by_code.get(code)
        if derived != "blocks":
            raise BundleSpecError(
                f"blocking finding {code!r} maps to registry disposition {derived!r}; an "
                "emitter must never soften a blocking finding (§5.4)"
            )
        kind = _residual_kind_for_code(code, FINDING_REGISTRY.get(code))
        source_text = str(
            detail.get("source_text") or detail.get("clause_text") or detail.get("message") or ""
        )
        if kind == "expiry_unverified" and not source_text:
            raise BundleSpecError(
                f"expiry_unverified residual for {code!r} lacks self-evidencing source_text (§5.4)"
            )
        _add_residual(
            _residual_row(
                kind=kind,
                diagnostic_code=code,
                role=finding_row["role"],
                blocking=True,
                address=finding_row["scope"]["address"],
                date_range=list(finding_row["scope"]["date_range"]),
                source_text=source_text,
                # §5.4: rule_id required where the producing surface carries
                # one; "" has fixed semantics — no grammar-family attribution
                # exists (FixedTermDiagnostic fails before family selection).
                rule_id=str(detail.get("rule_id") or ""),
                source_refs=list(finding_row["source_refs"]),
                finding_refs=[finding_row["finding_id"]],
                profile_effect={PROFILE_ID: "blocks"},
            )
        )

    # Trace spec §7: every source_ref WITHOUT a certified byte anchor needs a
    # kind=source_anchor_unavailable residual naming the transition and ref.
    # When a (transition, ref) pair earned a re-verified byte anchor above, it
    # is omitted from the unavailable ledger — the certified anchor on the
    # transition row's certified core IS its provenance. The fail-loud residual
    # remains for every ref that genuinely could not be anchored.
    for row in transition_rows:
        for ref in row["source_refs"]:
            if (row["transition_id"], ref) in anchored_refs:
                continue
            _add_residual(
                _residual_row(
                    kind="source_anchor_unavailable",
                    diagnostic_code=SOURCE_ANCHOR_UNAVAILABLE_CODE,
                    role="obligation",
                    blocking=False,
                    address=row["target_address"],
                    date_range=[row["effective_date"], None],
                    source_text="",
                    rule_id="",
                    source_refs=[ref],
                    finding_refs=[],
                    profile_effect={PROFILE_ID: disposition_by_code[SOURCE_ANCHOR_UNAVAILABLE_CODE]},
                    extra={"transition_id": row["transition_id"]},
                )
            )

    # CERT-13: fail closed before ANY ledger root is committed — an unregistered
    # code, a missing disposition, or a `blocks`->`permits` softening refuses the
    # whole emission (writer refusal only; see enforce_emit_registry_disposition).
    enforce_emit_registry_disposition(
        finding_rows=finding_rows,
        residual_rows=residual_rows,
        registered_codes=registered_codes,
        disposition_by_code=disposition_by_code,
    )

    residual_root = set_root(
        D_RESIDUAL_LEDGER, [leaf_hash(D_RESIDUAL_LEDGER, row) for row in residual_rows]
    )
    finding_root = set_root(
        D_FINDING_LEDGER, [leaf_hash(D_FINDING_LEDGER, row) for row in finding_rows]
    )

    # --- seam projection rows (§3.4, §5.5) ---
    intervals = _seam_universe_intervals(boundary, time_scope["to"])
    # Seam state rows are resolved THROUGH the live provision-state runtime
    # waist (`compile_provision_state_runtime`) — literally the same compile
    # the public seam service performs — never a hand-assembled subset of its
    # inputs. The runtime derives timeline breaks from the replay findings +
    # lineage, runs the temporal write-window scheduler, and serves the
    # SCHEDULED timelines plus unresolved breaks and scheduler deltas, so a
    # bundle row carries the same provision_status and derived_state_hash the
    # live seam serves for the identical query (a hand-assembled input subset
    # previously let a bundle row assert `absent`/`selected` where the live
    # seam refuses with `timeline_unverified` — a bundle must never certify
    # a weaker read than the seam itself performs).
    seam_runtime = draft_runtime if draft_runtime is not None else compile_seam_row_runtime(canonical_id)
    seam_entries: List[Dict[str, Any]] = []  # wrapper rows, parentage filled later
    projection_hashes: List[str] = []
    blocked_row_count = 0
    qualified_row_count = 0
    certification_statuses: List[str] = []
    for start, end in intervals:
        for addr in sorted(states_by_date[start]):
            payload = seam_runtime.resolve(
                provision=addr,
                as_of=start,
                jurisdiction="fi",
                query_type=_SEAM_QUERY_TYPE,
                territory=_SEAM_QUERY_TERRITORY,
            )
            # §3.4: only the payload's hash view is hashed (run-provenance
            # excluded); parentage is a wrapper member.
            projection_hash = projection_payload_hash(payload, SEAM_HASH_EXCLUDED_MEMBERS)
            projection_hashes.append(projection_hash)
            certification_status = certification_status_for_row(
                payload["provision_status"],
                row_address=addr,
                row_interval=(start, end),
                residual_rows=residual_rows,
                row_interval_terminal_closed=start == boundary[-1],
            )
            certification_statuses.append(certification_status)
            if certification_status == "blocked":
                blocked_row_count += 1
            if certification_status == "qualified":
                qualified_row_count += 1
            seam_entries.append(
                {
                    "projection_payload": payload,
                    "certification_status": certification_status,
                    "universe": {"address": addr, "interval": [start, end]},
                    "_projection_hash": projection_hash,
                }
            )
    seam_projection_root = set_root(D_PROJECTION_SEAM, projection_hashes)
    projection_root_preimage = {
        "seam": seam_projection_root,
        "dump": None,
        "transition_graph": None,
    }
    projection_root = leaf_hash(D_PROJECTION_ROOT, projection_root_preimage)

    # --- coverage artifacts (§4.1, §5.7; declared-coverage-only boundary) ---
    source_unit_rows: List[Dict[str, Any]] = []
    for identity in source_identities:
        aid = identity["source_artifact_id"]
        data = source_blobs[aid]
        if not any(aid in r["source_refs"] for r in transition_rows):
            raise BundleSpecError(
                f"coverage row for {aid} would claim compiled with no transition source-ref (§5.7)"
            )
        source_unit_rows.append(
            {
                # Document-granularity declared coverage: the writer enumerates
                # whole source artifacts, not intra-document units (§4.1 makes
                # declared coverage a committed claim, not a completeness one).
                "source_unit_id": f"{aid}:document",
                "source_anchor": {
                    "source_artifact_id": aid,
                    "locator": identity["locator"],
                    "span_unit": "byte",
                    "span": [0, len(data)],
                    "quote_hash": _sha256_rendered(data),
                },
                "classification": "operative",
                "source_unit_status": "compiled",
                "refs": [],
            }
        )
    potential_op_rows: List[Dict[str, Any]] = []
    for op in bundle.lo_ops:
        src = op.source
        sid = _engine_statute_id(src.statute_id) if src is not None and src.statute_id else engine_id
        aid = artifact_id_by_engine_sid.get(sid, base_artifact_id)
        data = source_blobs[aid]
        refs = sorted(set(op_transitions.get(op.op_id, [])))
        if not refs:
            notes.append(
                f"L2 op {op.op_id!r} produced no covering-state diff; declared as 'suppressed' "
                "in potential_operation_coverage"
            )
        potential_op_rows.append(
            {
                "potential_operation_id": op.op_id,
                "source_anchor": {
                    "source_artifact_id": aid,
                    "locator": next(
                        i["locator"] for i in source_identities if i["source_artifact_id"] == aid
                    ),
                    "span_unit": "byte",
                    "span": [0, len(data)],
                    "quote_hash": _sha256_rendered(data),
                },
                "classification": "compiled" if refs else "suppressed",
                "refs": refs,
                "action": str(op.action),
                "target": str(op.target) if op.target is not None else "",
            }
        )
    source_unit_coverage_root = set_root(
        D_SOURCE_UNIT_COVERAGE, [leaf_hash(D_SOURCE_UNIT_COVERAGE, r) for r in source_unit_rows]
    )
    potential_op_coverage_root = set_root(
        D_POTENTIAL_OP_COVERAGE, [leaf_hash(D_POTENTIAL_OP_COVERAGE, r) for r in potential_op_rows]
    )
    coverage_root = leaf_hash(
        D_COVERAGE,
        {
            "source_unit_coverage": source_unit_coverage_root,
            "potential_operation_coverage": potential_op_coverage_root,
        },
    )

    # --- residual summary + certificate status (§5.1, §5.2 — computed) ---
    by_kind: Dict[str, int] = {}
    blocking_count = qualified_count = observation_count = frontier_count = 0
    for row in residual_rows:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
        effect = residual_effect(row, PROFILE_ID)
        if effect == "blocks":
            blocking_count += 1
        elif effect == "qualifies":
            qualified_count += 1
        else:
            observation_count += 1
        if row["kind"] == "manual_frontier":
            frontier_count += 1
    residual_summary = {
        "blocking_count": blocking_count,
        "qualified_count": qualified_count,
        "observation_count": observation_count,
        "frontier_count": frontier_count,
        "by_kind": dict(sorted(by_kind.items())),
    }
    certificate_status = compute_certificate_status(
        residual_rows=residual_rows,
        certification_statuses=certification_statuses,
        registered_codes=registered_codes,
        extra_blocking_residual_count=extra_blocking_residual_count,
    )

    # WAIST #7 clean-claim gate (authority containment S0): a CLEAN dry-run dossier
    # requires the per-replay apply outcome to be CONSISTENT. An INCONSISTENT replay
    # (a write outside the conservative apply boundary) or a NO_WRITE_OBSERVED
    # replay (zero landed writes — not trivially clean §1.5) cannot be certified
    # clean here (it may still emit a BLOCKED dossier). This is a CONSISTENCY
    # predicate, never authority — it can never authorize a strict consolidated-law
    # write. On the green corpus every replay lands writes consistently, so this
    # never fires (0-delta). RED if the evidence is severed or the gate is ignored.
    if certificate_status == "clean":
        _require_consistent_apply_outcome(apply_outcome_consistency)

    projection_coverage = {
        "seam": {
            "universe_kind": "all_address_interval_states",
            "address_source": "materialization.covering_states",
            "interval_source": "time_axis.boundary_dates",
            "row_count": len(seam_entries),
            "omitted_row_count": 0,
            "blocked_row_count": blocked_row_count,
        }
    }

    # --- artifacts manifest (§4, exhaustive; absent families explicit null) ---
    artifacts = {
        "source_bundle": {
            "schema": D_SOURCE_BUNDLE,
            "root": source_bundle_root,
            "locator": "sources/",
        },
        # §4: REQUIRED index of §3.2 SourceArtifact identity rows; its root
        # IS source_bundle_root (no new root — index and bundle cannot drift).
        "source_artifact_index": {
            "schema": "lawvm.source_artifact_index.v0",
            "root": source_bundle_root,
            "locator": "sources/source_artifacts.json",
        },
        "profile_manifest": {
            "schema": D_STRICT_PROFILE,
            "root": profile_hash,
            "locator": "policy/strict_profile.json",
        },
        "interpretation_policy_manifest": {
            "schema": D_INTERPRETATION_POLICY,
            "root": policy_hash,
            "locator": "policy/interpretation_policy.json",
        },
        "projection_spec_manifest": {
            "schema": D_PROJECTION_SPECS,
            "root": projection_specs_hash,
            "locator": "policy/projection_specs.json",
        },
        "diagnostic_registry_manifest": {
            "schema": D_DIAGNOSTIC_REGISTRY,
            "root": diagnostic_registry_hash,
            "locator": "policy/diagnostic_registry.json",
        },
        # BOOT-01: the engine-derived disposition matrix manifest and the
        # policy-bindings object that aggregates the fold's policy-input roots.
        "disposition_matrix_manifest": {
            "schema": D_DISPOSITION_MATRIX,
            "root": disposition_matrix_hash,
            "locator": "policy/disposition_matrix.json",
        },
        "policy_bindings_manifest": {
            "schema": D_POLICY_BINDINGS,
            "root": policy_bindings_hash,
            "locator": "policy/policy_bindings.json",
        },
        "checker_contract_manifest": {
            "schema": D_CHECKER_CONTRACT,
            "root": checker_contract_hash,
            "locator": "policy/checker_contract.json",
        },
        "base_tree": {
            "schema": D_BASE_TREE,
            "root": base_tree_root,
            "locator": "materialization/base_tree.json",
        },
        "certified_tree_transition_trace": {
            "schema": D_TRACE,
            "root": certified_tree_transition_root,
            "locator": "trace/certified_tree_transitions.jsonl",
        },
        "content_blobs": {
            "schema": D_CONTENT_BLOBS,
            "root": content_blobs_root,
            "locator": "materialization/content_blobs.jsonl",
        },
        "materialization_index": {
            "schema": D_MATERIALIZATION,
            "root": materialization_root,
            "locator": "materialization/state_roots.jsonl",
        },
        "seam_projection_rows": {
            "schema": SEAM_SCHEMA,
            "root": seam_projection_root,
            "locator": "projections/seam_rows.jsonl",
        },
        "dump_projection_rows": None,
        "transition_graph_projection_rows": None,
        "residual_ledger": {
            "schema": D_RESIDUAL_LEDGER,
            "root": residual_root,
            "locator": "residue/residuals.jsonl",
        },
        "finding_ledger": {
            "schema": D_FINDING_LEDGER,
            "root": finding_root,
            "locator": "residue/findings.jsonl",
        },
        "source_unit_coverage": {
            "schema": D_SOURCE_UNIT_COVERAGE,
            "root": source_unit_coverage_root,
            "locator": "coverage/source_unit_coverage.jsonl",
        },
        "potential_operation_coverage": {
            "schema": D_POTENTIAL_OP_COVERAGE,
            "root": potential_op_coverage_root,
            "locator": "coverage/potential_operation_coverage.jsonl",
        },
        "stage_accounts": {
            "schema": D_STAGE_ACCOUNTS,
            "root": stage_accounts_root_value,
            "locator": "stages/stage_accounts.jsonl",
        },
        "apply_outcome_consistency": {
            "schema": D_APPLY_OUTCOME_CONSISTENCY,
            "root": apply_outcome_consistency_root_value,
            "locator": "stages/apply_outcome_consistency.jsonl",
        },
    }

    roots = {
        "source_bundle_root": source_bundle_root,
        "base_tree_root": base_tree_root,
        "certified_tree_transition_root": certified_tree_transition_root,
        "content_blobs_root": content_blobs_root,
        "materialization_root": materialization_root,
        "projection_root": projection_root,
        "residual_root": residual_root,
        "finding_root": finding_root,
        "coverage_root": coverage_root,
        # Additive per-stage attribution layer (WAIST #9); does NOT fold into the
        # flat residual/finding/coverage roots above (they stay value-identical).
        "stage_accounts_root": stage_accounts_root_value,
        # Additive apply-outcome consistency subroot (WAIST #7; authority
        # containment S0 — evidence, never authority); value-stable for a CONSISTENT
        # replay, never folds into the flat roots (0-delta).
        "apply_outcome_consistency_root": apply_outcome_consistency_root_value,
        # BOOT-01: the policy-bindings root — the trust root that content-binds
        # the registry/profile/disposition-matrix the certification fold depends
        # on. Committed in `roots` so it folds into certificate_root; a forged
        # policy input changes this and therefore the cert root (Pro §2).
        "policy_bindings_root": policy_bindings_hash,
    }

    envelope: Dict[str, Any] = {
        "schema": CERTIFICATE_SCHEMA,
        "claim_kind": "legal_work_temporal_text_state",
        "subject": {
            "jurisdiction": "fi",
            "work_id": f"fi:act:{canonical_id}",
            "work_kind": "normative_act",
            "local_id": canonical_id,
            "legacy_statute_id": canonical_id,
        },
        "scope": {"kind": "whole_work", "addresses": []},
        "time_scope": time_scope,
        "profile": {"profile_id": PROFILE_ID, "profile_hash": profile_hash},
        "interpretation_policy": {"policy_id": POLICY_ID, "policy_hash": policy_hash},
        "time_axis": {
            "change_dates_root": change_dates_root,
            "min_date": boundary[0],
            "max_date": boundary[-1],
        },
        "roots": roots,
        # BOOT-01 (Pro §3 / item C-3): name the root set honestly so a reader
        # cannot mistake WHICH members `certificate_root` commits. This is the
        # full per-work dossier root (every §3 subroot + the policy-bindings
        # trust root), NOT a sparse minimal-state pack. `root_members` is the
        # authoritative member list; verify_bundle asserts it equals the actual
        # `roots` keys.
        "certificate_root_profile": CERTIFICATE_ROOT_PROFILE,
        "root_members": sorted(roots),
        "certificate_status": certificate_status,
        "residual_summary": residual_summary,
        "projection_coverage": projection_coverage,
        "artifacts": artifacts,
        "checker_contract": checker_contract,
    }
    # §3.3: certificate_root commits to the COMPLETE envelope minus
    # certificate_id; certificate_id is derived from it.
    certificate_root = leaf_hash(D_CERT_ROOT, envelope)
    certificate_id = certificate_root
    envelope_with_id = dict(envelope)
    envelope_with_id["certificate_id"] = certificate_id

    # --- write the bundle ---
    out_path.mkdir(parents=True, exist_ok=True)
    _write_json(out_path / "certificate.json", envelope_with_id)
    for identity in source_identities:
        blob_path = out_path / identity["locator"]
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        blob_path.write_bytes(source_blobs[identity["source_artifact_id"]])
    _write_json(out_path / "sources" / "source_artifacts.json", source_identities)
    _write_json(out_path / "policy" / "strict_profile.json", profile_manifest)
    _write_json(out_path / "policy" / "interpretation_policy.json", policy_manifest)
    _write_json(out_path / "policy" / "projection_specs.json", projection_specs_manifest)
    _write_json(out_path / "policy" / "diagnostic_registry.json", diagnostic_registry_manifest)
    _write_json(
        out_path / "policy" / "disposition_matrix.json",
        {"schema": D_DISPOSITION_MATRIX, "matrix": disposition_matrix},
    )
    _write_json(out_path / "policy" / "policy_bindings.json", policy_bindings_manifest)
    _write_json(out_path / "policy" / "checker_contract.json", checker_contract_manifest)
    _write_jsonl(out_path / "trace" / "certified_tree_transitions.jsonl", transition_rows)
    (out_path / "trace" / "certified_tree_transitions.root").write_text(
        certified_tree_transition_root + "\n", encoding="utf-8"
    )
    _write_json(out_path / "materialization" / "base_tree.json", base_tree)
    _write_jsonl(out_path / "materialization" / "content_blobs.jsonl", blob_rows)
    _write_jsonl(out_path / "materialization" / "state_roots.jsonl", checkpoint_rows)
    wrapper_rows: List[Dict[str, Any]] = []
    for entry in seam_entries:
        wrapper_rows.append(
            {
                "projection_payload": entry["projection_payload"],
                "certification_status": entry["certification_status"],
                "universe": entry["universe"],
                "certificate": {
                    "certificate_id": certificate_id,
                    "certificate_root": certificate_root,
                    "projection_kind": "lawvm.provision_state",
                    "projection_schema": SEAM_SCHEMA,
                    "projection_spec_version": provision_state_spec_version,
                    "projection_spec_hash": seam_spec_hash,
                    "projection_hash": entry["_projection_hash"],
                    "inclusion_path": ["projections/seam_rows.jsonl"],
                },
            }
        )
    _write_jsonl(out_path / "projections" / "seam_rows.jsonl", wrapper_rows)
    _write_jsonl(out_path / "residue" / "residuals.jsonl", residual_rows)
    _write_jsonl(out_path / "residue" / "findings.jsonl", finding_rows)
    _write_jsonl(out_path / "coverage" / "source_unit_coverage.jsonl", source_unit_rows)
    _write_jsonl(out_path / "coverage" / "potential_operation_coverage.jsonl", potential_op_rows)
    _write_jsonl(out_path / "stages" / "stage_accounts.jsonl", stage_account_rows)
    _write_jsonl(
        out_path / "stages" / "apply_outcome_consistency.jsonl",
        [apply_outcome_consistency_row_value],
    )

    # Writer-side self-check: recompute every committed root from the bundle
    # files independently. Not a checker; raises on writer inconsistency.
    verify_bundle(out_path)

    # Register the bundle as a taint-checkable build (consumed_by_build
    # contract): the edges/record live in the persistent provenance graph,
    # AFTER artifact emission, never inside the certificate root (no
    # certificate_root <-> graph cycle).  Recorder failure propagates and
    # fails the emission — the artifact is then not considered published.
    import os

    from lawvm.core.build_consumption import record_build_in_store
    from lawvm.core.provenance_graph import ArtifactRef
    from lawvm.core.provenance_graph_storage import GraphStore

    resolved_graph_root = Path(
        graph_store_root
        or os.environ.get("LAWVM_GRAPH_STORE_ROOT")
        or "data/fi/v1/provenance_graph"
    )
    build_ref = record_build_in_store(
        GraphStore(resolved_graph_root),
        artifact_ref=ArtifactRef(
            artifact_type="certificate_bundle",
            artifact_id=certificate_id,
            content_hash=certificate_root,
        ),
        build_kind="cert",
        # Versioned schema string: "lawvm.certificate.v" + spec version
        # (CERTIFICATE_SCHEMA's bare major "v0" is subsumed by "v0.4.1").
        build_schema=f"lawvm.certificate.v{CERTIFICATE_SPEC_VERSION}",
        consumed_assertion_ids=(),  # the experimental writer admits no manual-claim assertions
        profile_fingerprint=profile_hash,
        source_bundle_hash=source_bundle_root,
        scope={"jurisdiction": "fi", "work_id": f"fi:act:{canonical_id}", "kind": "whole_work"},
        time_scope=dict(time_scope),
    )

    if not quiet:
        for note in notes:
            print(f"[certificate-bundle] note: {note}", flush=True)

    return BundleWriteResult(
        bundle_dir=str(out_path),
        certificate_id=certificate_id,
        build_id=build_ref.build_id,
        certificate_status=certificate_status,
        statute_id=canonical_id,
        title=bundle.title,
        boundary_dates=boundary,
        transition_count=len(transition_rows),
        seam_row_count=len(wrapper_rows),
        residual_count=len(residual_rows),
        finding_count=len(finding_rows),
        roots=dict(roots, certificate_root=certificate_root),
        writer_notes=notes,
    )


# ---------------------------------------------------------------------------
# Writer-side self-check (independent root recomputation; NOT checker v0)
# ---------------------------------------------------------------------------


def _vf_structural_hash(node: Mapping[str, Any]) -> str:
    """Independent §2.2 structural-hash recompute from a content_json dict."""
    h = hashlib.sha256()

    def _rec(n: Mapping[str, Any]) -> None:
        h.update(str(n.get("kind") or "").encode("utf-8"))
        h.update(b"\x00")
        h.update(str(n.get("label") or "").encode("utf-8"))
        h.update(b"\x00")
        h.update(str(n.get("text") or "").encode("utf-8"))
        h.update(b"\x01")
        for child in n.get("children") or []:
            _rec(child)
        h.update(b"\x02")

    _rec(node)
    return h.hexdigest()


def _vf_covering_state_hash(state: Mapping[str, str]) -> str:
    """Independent §8.1 covering-state hash recompute (bare-hex values)."""
    h = hashlib.sha256()
    for addr in sorted(state):
        h.update(addr.encode("utf-8"))
        h.update(b"\x00")
        h.update(state[addr].encode("utf-8"))
        h.update(b"\x01")
    return h.hexdigest()


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


@dataclasses.dataclass(frozen=True, slots=True)
class _SeamRowWrapper:
    payload: Mapping[str, Any]
    parentage: Mapping[str, Any]
    wrapper_status: str
    address: str
    interval: Tuple[str, str]


_UNRESOLVED_UNIVERSE_CONTRADICTING_STATUSES = frozenset(
    {
        "address_not_found",
        "ambiguous_address",
        "invalid_address",
        "invalid_query",
        "unsupported_jurisdiction",
    }
)
_TIMELINE_WINDOW_UNMATERIALIZED_CODE = "TEMPORAL.WINDOW_UNMATERIALIZED"
_TIMELINE_DISJOINT_INSERT_CODE = "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT"
_TIMELINE_OCCUPANCY_VIOLATION_CODE = "APPLY.OCCUPANCY_POLICY_VIOLATION"
_TIMELINE_FAILED_OPERATION_CODE = "APPLY.FAILED_OPERATION"


def _validated_seam_row_wrapper(value: object, *, row_number: int) -> _SeamRowWrapper:
    """Decode one closed seam wrapper before any verifier indexing occurs."""
    context = f"seam_rows.jsonl row {row_number}"
    if not isinstance(value, Mapping):
        raise BundleSelfCheckError(f"{context} wrapper must be an object")
    wrapper = cast("Mapping[str, object]", value)
    expected_keys = {
        "projection_payload",
        "certification_status",
        "universe",
        "certificate",
    }
    if set(wrapper) != expected_keys:
        missing = sorted(expected_keys - set(wrapper))
        extra = sorted(set(wrapper) - expected_keys)
        raise BundleSelfCheckError(
            f"{context} wrapper must carry exactly {sorted(expected_keys)}; "
            f"missing={missing}, extra={extra}"
        )
    payload = wrapper.get("projection_payload")
    universe = wrapper.get("universe")
    parentage = wrapper.get("certificate")
    wrapper_status = wrapper.get("certification_status")
    if not isinstance(payload, Mapping):
        raise BundleSelfCheckError(
            f"{context} projection_payload must be an object"
        )
    payload_map = cast("Mapping[str, Any]", payload)
    if not isinstance(universe, Mapping):
        raise BundleSelfCheckError(f"{context} universe must be an object")
    universe_map = cast("Mapping[str, object]", universe)
    if set(universe_map) != {"address", "interval"}:
        raise BundleSelfCheckError(
            f"{context} universe must carry exactly address and interval"
        )
    address = universe_map.get("address")
    interval = universe_map.get("interval")
    if type(address) is not str or not address:
        raise BundleSelfCheckError(f"{context} universe.address must be non-empty")
    if type(interval) is not list or len(interval) != 2:
        raise BundleSelfCheckError(
            f"{context} universe.interval must be a two-member JSON array"
        )
    interval_start, interval_end = interval
    if not _is_real_iso_date(interval_start):
        raise BundleSelfCheckError(
            f"{context} universe.interval start must be a real YYYY-MM-DD date"
        )
    if not _is_real_iso_date(interval_end):
        raise BundleSelfCheckError(
            f"{context} universe.interval end must be a real YYYY-MM-DD date"
        )
    if not isinstance(parentage, Mapping):
        raise BundleSelfCheckError(f"{context} certificate must be an object")
    parentage_map = cast("Mapping[str, Any]", parentage)
    parentage_keys = {
        "certificate_id",
        "certificate_root",
        "projection_kind",
        "projection_schema",
        "projection_spec_version",
        "projection_spec_hash",
        "projection_hash",
        "inclusion_path",
    }
    if set(parentage_map) != parentage_keys:
        raise BundleSelfCheckError(
            f"{context} certificate parentage must carry exactly the closed member set"
        )
    for member in parentage_keys - {"inclusion_path"}:
        if (
            type(parentage_map.get(member)) is not str
            or not parentage_map.get(member)
        ):
            raise BundleSelfCheckError(
                f"{context} certificate.{member} must be a non-empty string"
            )
    if parentage_map.get("inclusion_path") != ["projections/seam_rows.jsonl"]:
        raise BundleSelfCheckError(
            f"{context} certificate.inclusion_path must name seam_rows.jsonl"
        )
    if type(wrapper_status) is not str or not wrapper_status:
        raise BundleSelfCheckError(
            f"{context} certification_status must be a non-empty string"
        )
    return _SeamRowWrapper(
        payload=payload_map,
        parentage=parentage_map,
        wrapper_status=wrapper_status,
        address=address,
        interval=(cast(str, interval_start), cast(str, interval_end)),
    )


def _verify_seam_row_subject_selector_identity(
    *,
    payload: Mapping[str, Any],
    wrapper: _SeamRowWrapper,
    subject: object,
    expected_interval_end: str,
) -> None:
    """Bind one row to the envelope subject and complete universe selector.

    Bundle rows are emitted at the start of each committed address interval.
    The wrapper universe therefore owns the exact address/start/end identity,
    and every payload is bound to the writer's single governing/null query
    profile. Neither another selection regime nor an unresolved claim about
    the known member can enter a status fold.
    """
    if not isinstance(subject, Mapping):
        raise BundleSelfCheckError("certificate subject must be an object")
    subject_map = cast("Mapping[str, object]", subject)
    subject_jurisdiction = subject_map.get("jurisdiction")
    subject_local_id = subject_map.get("local_id")
    subject_legacy_id = subject_map.get("legacy_statute_id")
    _require(
        type(subject_jurisdiction) is str and bool(subject_jurisdiction),
        "certificate subject.jurisdiction must be a non-empty exact string",
    )
    _require(
        type(subject_local_id) is str and bool(subject_local_id),
        "certificate subject.local_id must be a non-empty exact string",
    )
    _require(
        type(subject_legacy_id) is str and bool(subject_legacy_id),
        "certificate subject.legacy_statute_id must be a non-empty exact string",
    )
    _require(
        payload.get("jurisdiction") == subject_jurisdiction,
        "seam row payload jurisdiction does not match the certificate subject",
    )
    _require(
        payload.get("statute_id") == subject_local_id
        and payload.get("statute_id") == subject_legacy_id,
        "seam row payload statute_id does not match the certificate subject join key",
    )
    query = payload.get("query")
    _require(isinstance(query, Mapping), "seam row payload query must be an object")
    query_map = cast("Mapping[str, object]", query)
    _require(
        query_map.get("statute_id") == payload.get("statute_id"),
        "seam row query.statute_id does not match payload statute_id",
    )
    _require(
        query_map.get("provision") == wrapper.address,
        "seam row query.provision does not match wrapper universe.address",
    )
    _require(
        query_map.get("as_of") == wrapper.interval[0],
        "seam row query.as_of must equal wrapper universe.interval start",
    )
    _require(
        query_map.get("query_type") == _SEAM_QUERY_TYPE,
        "seam row query.query_type does not match the pinned governing profile",
    )
    _require(
        query_map.get("territory") is _SEAM_QUERY_TERRITORY,
        "seam row query.territory does not match the pinned null-territory profile",
    )
    _require(
        wrapper.interval[1] == expected_interval_end,
        "seam row universe.interval end does not match the committed boundary "
        "list and time_scope.to terminal bound",
    )
    resolved_address = payload.get("resolved_address")
    if resolved_address is not None:
        _require(
            isinstance(resolved_address, Mapping),
            "seam row resolved_address must be an object or null",
        )
        resolved_map = cast("Mapping[str, object]", resolved_address)
        _require(
            resolved_map.get("text") == wrapper.address,
            "seam row resolved_address does not match wrapper universe.address",
        )
    status = payload.get("provision_status")
    _require(
        status not in _UNRESOLVED_UNIVERSE_CONTRADICTING_STATUSES,
        f"seam row status {status!r} contradicts its exact wrapper universe member",
    )


def _finding_work_ids(row: Mapping[str, Any]) -> frozenset[str]:
    work_ids: set[str] = set()
    detail = row.get("detail")
    if isinstance(detail, Mapping):
        for member in ("amendment_id", "incoming_source_statute"):
            value = detail.get(member)
            if type(value) is str and value:
                work_ids.add(value)
    source_refs = row.get("source_refs")
    if isinstance(source_refs, (list, tuple)):
        prefix = "fi.finlex.alkup."
        for source_ref in source_refs:
            if type(source_ref) is not str or not source_ref.startswith(prefix):
                continue
            suffix = source_ref.removeprefix(prefix)
            year, separator, number = suffix.partition(".")
            if separator and year and number:
                work_ids.add(f"{year}/{number}")
    return frozenset(work_ids)


def _timeline_break_matches_finding(
    timeline_break: Mapping[str, object],
    finding: Mapping[str, Any],
) -> bool:
    """Check one recorded 0.4 witness with the historical finding shape."""
    detail = finding.get("detail")
    if not isinstance(detail, Mapping):
        return False
    detail_map = cast("Mapping[str, object]", detail)
    finding_code = finding.get("diagnostic_code")
    break_code = timeline_break.get("diagnostic_code")
    amendment_id = timeline_break.get("amendment_id")
    if type(amendment_id) is not str or amendment_id not in _finding_work_ids(
        finding
    ):
        return False
    if break_code == _TIMELINE_WINDOW_UNMATERIALIZED_CODE:
        if finding_code != _TIMELINE_DISJOINT_INSERT_CODE:
            return False
        target_section, target_chapter = occupancy_display_labels(
            detail_map, occupancy_address_from_detail(detail_map),
        )
        expected_window = {
            "start": str(detail_map.get("incoming_effective") or ""),
            "end": str(detail_map.get("incoming_expires") or ""),
            "bounds": "start_inclusive_end_exclusive",
            "source_statute": amendment_id,
            "occupant_source_statute": str(
                detail_map.get("occupant_source_statute") or ""
            ),
            "occupant_effective": str(detail_map.get("occupant_effective") or ""),
            "rule_id": str(detail_map.get("rule_id") or ""),
        }
        return dict(timeline_break) == {
            "amendment_id": amendment_id,
            "diagnostic_code": _TIMELINE_WINDOW_UNMATERIALIZED_CODE,
            "scope": "window",
            "target_unit_kind": "section",
            "target_section": target_section,
            "target_chapter": target_chapter,
            "effective": expected_window["start"],
            "reason": expected_window["rule_id"],
            "window": expected_window,
        }
    if finding_code != break_code:
        return False
    if break_code == _TIMELINE_OCCUPANCY_VIOLATION_CODE:
        if detail_map.get("allowed_non_primary"):
            return False
        target_section, target_chapter = occupancy_display_labels(
            detail_map, occupancy_address_from_detail(detail_map),
        )
        if "target_address" not in detail_map and not target_chapter:
            # Draft 0.4 wrote the chapter of an occupancy violation in ctx_label.
            # This decodes historical records only; it never establishes a replay address.
            prefix, marker, _ = str(detail_map.get("ctx_label") or "").partition(" luku ")
            if marker and prefix.strip():
                target_chapter = prefix.rsplit(maxsplit=1)[-1]
        return all(
            (
                timeline_break.get("scope")
                == ("address" if target_section else "statute"),
                timeline_break.get("target_unit_kind") == "section",
                timeline_break.get("target_section") == target_section,
                timeline_break.get("target_chapter") == target_chapter,
                timeline_break.get("reason")
                == str(detail_map.get("current_occupancy") or ""),
            )
        )
    if break_code == _TIMELINE_FAILED_OPERATION_CODE:
        return all(
            (
                timeline_break.get("scope") == "address",
                timeline_break.get("target_unit_kind")
                == str(detail_map.get("target_unit_kind") or ""),
                timeline_break.get("target_section")
                == str(detail_map.get("target_section") or ""),
                timeline_break.get("target_chapter")
                == str(detail_map.get("target_chapter") or ""),
                timeline_break.get("reason")
                == str(detail_map.get("reason_code") or ""),
            )
        )
    return all(
        (
            detail_map.get("timeline_fatal") is True,
            timeline_break.get("scope") == "statute",
            timeline_break.get("target_unit_kind") == "",
            timeline_break.get("target_section") == "",
            timeline_break.get("target_chapter") == "",
            timeline_break.get("reason")
            == str(detail_map.get("reason_code") or ""),
        )
    )


def _timeline_status_matches_bundle_finding(
    payload: Mapping[str, Any],
    finding_rows: Sequence[Mapping[str, Any]],
) -> bool:
    integrity = payload.get("timeline_integrity")
    if not isinstance(integrity, Mapping):
        return False
    anchor = integrity.get("broken_at")
    return isinstance(anchor, Mapping) and any(
        _timeline_break_matches_finding(anchor, finding) for finding in finding_rows
    )


def _schedule_matches_window(
    delta: object, window: TimelineBreak,
) -> bool:
    if not isinstance(delta, Mapping) or not isinstance(delta.get("interval"), Mapping):
        return False
    interval = delta["interval"]
    return (
        window.scope == "window"
        and window.target_address is not None
        and window.target_address.special is None
        and window.target_address == window.occupant_address
        and bool(window.op_id and window.occupant_op_id and window.occupant_source_statute)
        and bool(window.window_start and window.window_end and window.window_start < window.window_end)
        and window.window_end == window.occupant_effective
        and window.rule_id == "temporally_disjoint_twin_insert"
        and delta.get("diagnostic_code") == _TIMELINE_WINDOW_UNMATERIALIZED_CODE
        and delta.get("schedule_status") == "materialized"
        and interval.get("target_address") == legal_address_wire(window.target_address)
        and interval.get("source_work_id") == window.amendment_id
        and interval.get("op_id") == window.op_id
        and interval.get("effective") == window.window_start
        and interval.get("expires") == window.window_end
        and interval.get("origin_rule_id") == window.rule_id
        and delta.get("occupant_source_work_id") == window.occupant_source_statute
        and delta.get("occupant_effective") == window.occupant_effective
        and delta.get("occupant_op_id") == window.occupant_op_id
    )


@dataclasses.dataclass(frozen=True, slots=True)
class _DraftTimelineEvidence:
    breaks: tuple[TimelineBreak, ...]
    schedules: Mapping[LegalAddress, Sequence[Mapping[str, Any]]]
    ordinal_displays: frozenset[str]


def _timeline_break_boundaries(breaks: Iterable[TimelineBreak]) -> set[str]:
    dates = {item.effective for item in breaks if item.scope != "window" and item.effective}
    for item in breaks:
        if item.scope == "window" and item.window_start and item.window_start < item.window_end:
            dates.update((item.window_start, item.window_end))
    return dates


def _draft_timeline_evidence(
    findings: Sequence[Mapping[str, Any]],
) -> _DraftTimelineEvidence:
    """Rebuild the entire timeline scope independently of the served rows."""
    breaks: dict[TimelineBreak, None] = {}
    claims: dict[LegalAddress, list[TimelineBreak]] = {}
    violations: dict[OccupancyObservationKey, list[TimelineBreak]] = {}
    materialized: dict[TimelineBreak, Mapping[str, Any]] = {}
    for finding in findings:
        kind = finding.get("diagnostic_code")
        detail = finding.get("detail")
        if not isinstance(detail, Mapping) or type(kind) is not str:
            raise BundleSelfCheckError("draft finding ledger entry lacks typed diagnostic or detail")
        source = finding.get("timeline_source_work_id")
        item = timeline_break_from_finding(kind, source if type(source) is str else "", detail)
        if item is None:
            continue
        named_sources = _finding_work_ids(finding)
        _require(
            type(source) is str and bool(source) and item.amendment_id == source
            and (not named_sources or source in named_sources),
            "draft timeline finding lacks its exact source work identity",
        )
        if item.scope != "window" and item.diagnostic_code != _TIMELINE_OCCUPANCY_VIOLATION_CODE:
            effective = finding.get("timeline_lineage_effective")
            _require(
                type(effective) is str and (not effective or _is_real_iso_date(effective)),
                "draft timeline finding lacks its independently dated lineage witness",
            )
            item = dataclasses.replace(item, effective=effective)
        if item not in breaks:
            breaks[item] = None
            if item.scope == "window" and item.target_address is not None:
                claims.setdefault(item.target_address, []).append(item)
            if item.diagnostic_code == _TIMELINE_OCCUPANCY_VIOLATION_CODE:
                key = occupancy_observation_key(item.target_address, item.amendment_id, item.op_id)
                if key is not None:
                    violations.setdefault(key, []).append(item)
        if "timeline_schedule_delta" in finding:
            delta = finding["timeline_schedule_delta"]
            _require(
                _schedule_matches_window(delta, item)
                and (item not in materialized or materialized[item] == delta),
                "draft timeline finding does not bind one exact materialized window",
            )
            materialized[item] = delta

    schedules: dict[LegalAddress, list[Mapping[str, Any]]] = {}
    retired = set(materialized)
    for window, delta in materialized.items():
        address = window.target_address
        if address is None or has_competing_window(window, claims[address]):
            raise BundleSelfCheckError("draft schedule has competing or unscoped window findings")
        if window.reconciles_occupancy:
            key = occupancy_observation_key(address, window.amendment_id, window.op_id)
            matching = violations.get(key, ()) if key is not None else ()
            _require(
                matches_reconciled_occupancy(window, matching),
                "draft schedule does not reconcile one matching occupancy operation",
            )
            retired.update(matching)
        schedules.setdefault(address, []).append(delta)
    return _DraftTimelineEvidence(
        tuple(item for item in breaks if item not in retired),
        schedules,
        frozenset(
            str(item.target_address) for item in breaks
            if item.target_address is not None and item.target_address.ordinals
        ),
    )


def _verify_draft_timeline_projection(
    wrapper: _SeamRowWrapper, evidence: _DraftTimelineEvidence,
) -> None:
    payload = wrapper.payload
    address = None
    try:
        if payload.get("resolved_address") is not None:
            address = _check_state_address_wire(
                payload["resolved_address"], member="resolved_address", include_identity=True,
            )
    except (TypeError, ValueError) as exc:
        raise BundleSelfCheckError(f"draft timeline projection address is malformed: {exc}") from exc
    _require(
        address is None or (str(address) == wrapper.address and not address.ordinals),
        "draft certificate universe cannot bind an ordinal or a different resolved address",
    )
    _require(
        not any(
            wrapper.address == display or wrapper.address.startswith(f"{display}/")
            for display in evidence.ordinal_displays
        ),
        "draft certificate universe cannot distinguish an ordinal-scoped timeline finding",
    )
    _require(
        address is not None or payload.get("address_candidates") == [],
        "draft certificate universe cannot bind an unresolved set of address candidates",
    )
    as_of = wrapper.interval[0]
    relevant = _relevant_timeline_breaks(
        evidence.breaks, address=address, candidates=(), requested=wrapper.address, as_of=as_of,
        include_identity=True,
    )
    marker, expected, blocking = _timeline_integrity_payloads(relevant, as_of, include_identity=True)
    supplied = payload.get("timeline_integrity")
    if expected is not None and address is None:
        expected["resolution_status"] = "address_not_found"
    _require(
        supplied == expected and payload.get("timeline_broken_at") == marker,
        "seam row timeline evidence does not match the complete dated bundle-local findings",
    )
    status = payload["provision_status"]
    _require(
        not blocking or status in {"timeline_unverified", "materialization_unverified"},
        "seam row status ignores a governing bundle-local timeline break",
    )
    if status == "selected" and address is not None:
        expected_deltas = [
            delta for delta in evidence.schedules.get(address, ())
            if delta["interval"]["effective"] <= as_of < delta["interval"]["expires"]
        ]
        schedule = payload.get("temporal_schedule")
        _require(
            (schedule is None and not expected_deltas)
            or (isinstance(schedule, Mapping) and schedule.get("deltas") == expected_deltas),
            "seam row temporal schedule does not match its exact bundle-local materialization",
        )


def _expiry_status_matches_bundle_ledger(
    payload: Mapping[str, Any],
    finding_rows: Sequence[Mapping[str, Any]],
    residual_rows: Sequence[Mapping[str, Any]],
) -> bool:
    expiry = payload.get("expiry")
    if not isinstance(expiry, Mapping):
        return False
    diagnostic = expiry.get("diagnostic")
    if type(diagnostic) is not str or not diagnostic:
        return False
    finding_ids = {
        finding.get("finding_id")
        for finding in finding_rows
        if finding.get("diagnostic_code") == diagnostic
        and finding.get("phase") == "fixed_term_expiry"
        and type(finding.get("finding_id")) is str
    }
    return any(
        residual.get("diagnostic_code") == diagnostic
        and isinstance(residual.get("finding_refs"), (list, tuple))
        and any(ref in finding_ids for ref in residual["finding_refs"])
        for residual in residual_rows
    )


def _projection_status_matches_bundle_ledger(
    payload: Mapping[str, Any],
    *,
    finding_rows: Sequence[Mapping[str, Any]],
    residual_rows: Sequence[Mapping[str, Any]],
) -> bool:
    status = payload.get("provision_status")
    if status == "timeline_unverified":
        return _timeline_status_matches_bundle_finding(payload, finding_rows)
    if status == "expiry_unverified":
        return _expiry_status_matches_bundle_ledger(
            payload,
            finding_rows,
            residual_rows,
        )
    return False


def _registered_seam_projection_spec(value: object) -> Mapping[str, Any]:
    """Decode the manifest entry that owns the seam projection identity."""
    if not isinstance(value, Mapping):
        raise BundleSelfCheckError("projection-spec manifest must be an object")
    manifest = cast("Mapping[str, object]", value)
    projections = manifest.get("projections")
    if not isinstance(projections, Mapping):
        raise BundleSelfCheckError(
            "projection-spec manifest projections must be an object"
        )
    projections_map = cast("Mapping[str, object]", projections)
    seam = projections_map.get("seam")
    if not isinstance(seam, Mapping):
        raise BundleSelfCheckError(
            "projection-spec manifest lacks the registered seam family"
        )
    seam_map = cast("Mapping[str, Any]", seam)
    required = {"schema", "spec_version", "spec_hash", "hash_excluded_members"}
    if set(seam_map) != required:
        raise BundleSelfCheckError(
            "registered seam projection spec must carry exactly the closed member set"
        )
    for member in ("schema", "spec_version", "spec_hash"):
        if type(seam_map.get(member)) is not str or not seam_map.get(member):
            raise BundleSelfCheckError(
                f"registered seam projection spec {member} must be a non-empty string"
            )
    excluded = seam_map.get("hash_excluded_members")
    if (
        type(excluded) is not list
        or any(type(member) is not str or not member for member in excluded)
        or len(set(excluded)) != len(excluded)
    ):
        raise BundleSelfCheckError(
            "registered seam hash_excluded_members must be a duplicate-free string list"
        )
    version = seam_map["spec_version"]
    _require(
        version in {"0.4", "0.5"}
        and seam_map["schema"] == SEAM_SCHEMA
        and seam_map["spec_hash"] == _seam_spec_hash(version)
        and excluded == list(SEAM_HASH_EXCLUDED_MEMBERS),
        "seam manifest does not identify the pinned projection contract",
    )
    return seam_map


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BundleSelfCheckError(message)


def _seam_hash_member(mapping: Any, key: str, context: str) -> Any:
    if not isinstance(mapping, Mapping) or key not in mapping:
        raise BundleSelfCheckError(
            f"seam row {context} lacks required derived_state_hash preimage member {key!r}"
        )
    return mapping[key]


def _seam_hash_block(mapping: Any, keys: Tuple[str, ...], context: str) -> Dict[str, Any]:
    """Project EXACTLY the named preimage keys; extra members refuse loudly."""
    block = {key: _seam_hash_member(mapping, key, context) for key in keys}
    extra = set(mapping) - set(keys)
    if extra:
        raise BundleSelfCheckError(
            f"seam row {context} carries members outside the documented "
            f"derived_state_hash preimage: {sorted(extra)}"
        )
    return block


def seam_payload_derived_state_hash(payload: Mapping[str, Any]) -> str:
    """Independently recompute a seam payload's ``derived_state_hash``.

    Seam spec §3 preimage over EXACTLY the documented members as emitted:
    ``schema``, ``provision_status``, ``jurisdiction``, ``statute_id``, the
    echoed ``query`` {statute_id, provision, as_of, query_type, territory},
    ``resolved_address`` {path, special, text} | null, ``lineage``
    {lineage_status, address_chain, migration_event_count_considered} | null
    (null for unresolved responses even though a lineage block is emitted;
    the emitted ``lineage.fingerprint*`` members are excluded), ``version``
    {effective, enacted, expires, variant_kind, content_state, applicability}
    | null, ``content_hash``, plus the conditional ``expiry`` /
    ``timeline_broken_at``+``timeline_integrity`` /
    ``materialization_integrity`` members exactly as emitted. Canonical
    encoding: ``json.dumps(ensure_ascii=True, sort_keys=True,
    separators=(",", ":"), allow_nan=False)`` then sha256 of the UTF-8
    bytes.
    """
    query = _seam_hash_block(
        _seam_hash_member(payload, "query", "payload"),
        ("statute_id", "provision", "as_of", "query_type", "territory"),
        "query",
    )
    resolved_address = _seam_hash_member(payload, "resolved_address", "payload")
    if resolved_address is not None:
        address_members = ("path", "special", "text")
        if payload.get("spec_version") == "0.5" and isinstance(resolved_address, Mapping):
            address_members += tuple(name for name in ("root", "ordinals") if name in resolved_address)
        resolved_address = _seam_hash_block(resolved_address, address_members, "resolved_address")
        # Hashed lineage is the reduced control block; it is null for
        # unresolved responses even though those emit a lineage wire block.
        lineage: Optional[Dict[str, Any]] = {
            key: _seam_hash_member(
                _seam_hash_member(payload, "lineage", "payload"), key, "lineage"
            )
            for key in (
                "lineage_status",
                "address_chain",
                "migration_event_count_considered",
            )
        }
    else:
        lineage = None
    version = payload.get("version")
    if version is not None:
        version = _seam_hash_block(
            version,
            (
                "effective",
                "enacted",
                "expires",
                "variant_kind",
                "content_state",
                "applicability",
            ),
            "version",
        )
    preimage: Dict[str, Any] = {
        "schema": _seam_hash_member(payload, "schema", "payload"),
        "provision_status": _seam_hash_member(payload, "provision_status", "payload"),
        "jurisdiction": _seam_hash_member(payload, "jurisdiction", "payload"),
        "statute_id": _seam_hash_member(payload, "statute_id", "payload"),
        "query": query,
        "resolved_address": resolved_address,
        "lineage": lineage,
        "version": version,
        "content_hash": _seam_hash_member(
            _seam_hash_member(payload, "hashes", "payload"), "content_hash", "hashes"
        ),
    }
    if "expiry" in payload:
        preimage["expiry"] = payload["expiry"]
    if "timeline_integrity" in payload:
        preimage["timeline_broken_at"] = payload.get("timeline_broken_at")
        preimage["timeline_integrity"] = payload["timeline_integrity"]
    if "materialization_integrity" in payload:
        preimage["materialization_integrity"] = payload["materialization_integrity"]
    encoded = json.dumps(
        preimage,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def check_seam_row_state_payload(payload: Mapping[str, Any]) -> None:
    """Validate one committed seam state row through the SHARED seam codec.

    Three checks, all typed refusals (never warnings):

    * ``check_state_payload_status_relations`` — the schema/version-keyed
      status family validator: closed version values/shapes, status-specific
      evidence, asserted-value/withholding relations, and local
      selector/address/date consistency.

    * ``check_state_payload_materialization_invariant`` — the API-layer
      shared codec: decodes any ``materialization_integrity`` projection,
      re-derives the blocking verdict from the cause population, and enforces
      the §7.5 status/withholding contract (a blocking account is legal under
      exactly ``materialization_unverified``).
    * ``derived_state_hash`` recompute — the row's recorded consumer
      commitment must equal an independent re-derivation from the seam spec
      §3 preimage members, so a stored row whose asserted state was edited
      after hashing (or whose hash was left stale) can never verify.
    """
    # TOTAL row-id derivation: a malformed row (query missing, or not an
    # object at all) must still be NAMED by the typed refusal below — the
    # naming read itself must never escape as a raw shape error.
    query = payload.get("query") if isinstance(payload, Mapping) else None
    if isinstance(query, Mapping):
        row_id = f"{query.get('provision')!r}@{query.get('as_of')!r}"
    else:
        row_id = "<malformed: query is not an object>"
    try:
        # The conversion is scoped to exactly this shared-codec read of the
        # row: the codec raises ValueError for contract violations, and a
        # malformed row SHAPE (non-mapping payload, mistyped members) escapes
        # it as TypeError/AttributeError/KeyError — all of them are the same
        # verdict here, a typed refusal of the row, never a raw traceback.
        check_state_payload_status_relations(payload)
        check_state_payload_materialization_invariant(payload)
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise BundleSelfCheckError(
            f"seam row {row_id} fails the shared state relation codecs: {exc}"
        ) from exc
    recorded = _seam_hash_member(
        _seam_hash_member(payload, "hashes", "payload"),
        "derived_state_hash",
        "hashes",
    )
    recomputed = seam_payload_derived_state_hash(payload)
    _require(
        recorded == recomputed,
        f"seam row {row_id} derived_state_hash does not recompute from the "
        "seam spec §3 preimage members (stored state and recorded hash disagree)",
    )


def verify_bundle(bundle_dir: str | Path) -> Dict[str, str]:
    """Recompute every committed root from bundle contents and compare.

    Writer-side self-check ONLY. This function asserts the writer's internal
    consistency (roots, status algebra, coverage universes recompute from the
    emitted artifacts). It is NOT checker v0, performs no trace-precondition
    replay against claims, and never produces a verdict — a passing
    self-check does not make the bundle a checked certificate.
    """
    bundle_path = Path(bundle_dir)
    envelope = json.loads((bundle_path / "certificate.json").read_text(encoding="utf-8"))
    roots: Dict[str, str] = envelope["roots"]
    artifacts = envelope["artifacts"]
    recomputed: Dict[str, str] = {}

    # WAIST #8 load-bearing branch (FIRST content self-check, before any root
    # recompute): the materialization stage account's coverage must be CLEAN for a
    # clean certificate. A degraded/violating materialization (`coverage.violation
    # > 0` or a blocking residual) makes a clean dossier impossible —
    # `verify_bundle` re-asserts it from the COMMITTED rows so the
    # discarded-coverage failure class cannot be silently certified. Placed first
    # so this branch's specific diagnostic fires before unrelated guards.
    if envelope["certificate_status"] == "clean":
        _verify_materialization_stage_clean(
            _read_jsonl(bundle_path / artifacts["stage_accounts"]["locator"])
        )
        # WAIST #7 clean-claim recompute (authority containment S0): a clean
        # certificate MUST carry a CONSISTENT apply-outcome-consistency row.
        # Re-asserted from the COMMITTED row so a severed evidence (dropped to
        # NO_WRITE_OBSERVED/INCONSISTENT) makes the self-check raise
        # BundleSelfCheckError — the guard-liveness property.
        _verify_apply_outcome_consistency_clean(
            _read_jsonl(
                bundle_path / artifacts["apply_outcome_consistency"]["locator"]
            )
        )

    # apply-outcome consistency subroot (additive): recompute from the committed row.
    apply_outcome_consistency_rows = _read_jsonl(
        bundle_path / artifacts["apply_outcome_consistency"]["locator"]
    )
    _require(
        len(apply_outcome_consistency_rows) == 1,
        "apply_outcome_consistency artifact must carry exactly one row "
        f"(found {len(apply_outcome_consistency_rows)})",
    )
    recomputed["apply_outcome_consistency_root"] = leaf_hash(
        D_APPLY_OUTCOME_CONSISTENCY, apply_outcome_consistency_rows[0]
    )

    # sources
    identities = json.loads(
        (bundle_path / artifacts["source_artifact_index"]["locator"]).read_text(encoding="utf-8")
    )
    for identity in identities:
        data = (bundle_path / identity["locator"]).read_bytes()
        _require(
            _sha256_rendered(data) == identity["raw_source_hash"],
            f"raw_source_hash mismatch for {identity['source_artifact_id']}",
        )
    recomputed["source_bundle_root"] = set_root(
        D_SOURCE_BUNDLE, [leaf_hash(D_SOURCE_ARTIFACT, identity) for identity in identities]
    )

    # base tree
    base_tree = json.loads(
        (bundle_path / artifacts["base_tree"]["locator"]).read_text(encoding="utf-8")
    )
    recomputed["base_tree_root"] = leaf_hash(D_BASE_TREE, base_tree)

    # content blobs: structural hashes recompute from content_json
    blob_rows = _read_jsonl(bundle_path / artifacts["content_blobs"]["locator"])
    blob_hashes: set[str] = set()
    for row in blob_rows:
        bare = row["content_hash"].removeprefix("sha256:")
        _require(
            _vf_structural_hash(row["content_json"]) == bare,
            f"content blob {row['content_hash']} does not recompute from content_json",
        )
        blob_hashes.add(bare)
    recomputed["content_blobs_root"] = set_root(
        D_CONTENT_BLOBS, [leaf_hash(D_CONTENT_BLOB, row) for row in blob_rows]
    )

    # trace: leaf/list roots over the certified core, ordering rules
    transition_rows = _read_jsonl(
        bundle_path / artifacts["certified_tree_transition_trace"]["locator"]
    )
    leaves = []
    prev_seq = 0
    prev_date = ""
    for row in transition_rows:
        _require(row["sequence"] > prev_seq, f"sequence not strictly increasing at {row['transition_id']}")
        _require(
            row["effective_date"] >= prev_date,
            f"effective_date decreasing at {row['transition_id']}",
        )
        prev_seq, prev_date = row["sequence"], row["effective_date"]
        leaves.append(leaf_hash(D_TRANSITION, _certified_core(row)))
    recomputed["certified_tree_transition_root"] = list_root(D_TRACE, leaves)
    root_file = (bundle_path / "trace" / "certified_tree_transitions.root").read_text(
        encoding="utf-8"
    ).strip()
    _require(root_file == recomputed["certified_tree_transition_root"], "trace .root file mismatch")

    # fold the trace from the base tree; recompute checkpoints + universe
    checkpoint_rows = _read_jsonl(bundle_path / artifacts["materialization_index"]["locator"])
    base_units = {u["address"]: u["content_hash"].removeprefix("sha256:") for u in base_tree["units"]}
    state: Dict[str, str] = dict(base_units)
    transitions_by_date: Dict[str, List[Dict[str, Any]]] = {}
    for row in transition_rows:
        transitions_by_date.setdefault(row["effective_date"], []).append(row)
    boundary = [row["date"] for row in checkpoint_rows]
    _require(bool(boundary), "materialization index must declare at least one boundary date")
    _require(
        all(_is_real_iso_date(boundary_date) for boundary_date in boundary),
        "checkpoint boundary dates must be real YYYY-MM-DD dates",
    )
    _require(
        boundary == sorted(set(boundary)),
        "checkpoint boundary dates must be strictly increasing",
    )
    declared_dates = set(boundary)
    for row in transition_rows:
        _require(
            row["effective_date"] in declared_dates,
            f"transition {row['transition_id']} effective_date outside declared change dates",
        )
    states_by_date: Dict[str, Dict[str, str]] = {}
    for checkpoint in checkpoint_rows:
        date = checkpoint["date"]
        batch = transitions_by_date.get(date, [])
        touched: set[str] = set()
        for row in batch:
            addr = row["target_address"]
            _require(addr not in touched, f"duplicate target {addr} in date-batch {date}")
            touched.add(addr)
            pre = row["pre_hash"].removeprefix("sha256:") if row["pre_hash"] else ""
            _require(
                state.get(addr, "") == pre,
                f"pre_hash mismatch folding {row['transition_id']}",
            )
            if row["action"] == "set_subtree":
                post = row["post_hash"].removeprefix("sha256:")
                _require(post != "", f"set_subtree with empty post_hash at {row['transition_id']}")
                _require(
                    row["payload_hash"] == row["post_hash"],
                    f"payload_hash != post_hash at {row['transition_id']}",
                )
                _require(post in blob_hashes, f"payload blob missing for {row['transition_id']}")
                state[addr] = post
            elif row["action"] == "delete_subtree":
                _require(row["post_hash"] == "", f"delete_subtree with post_hash at {row['transition_id']}")
                state.pop(addr, None)
            else:
                raise BundleSelfCheckError(f"unknown action {row['action']!r} at {row['transition_id']}")
        _require(
            "sha256:" + _vf_covering_state_hash(state) == checkpoint["tree_hash"],
            f"checkpoint tree_hash mismatch at {date}",
        )
        _require(
            checkpoint["active_unit_count"] == len(state),
            f"checkpoint active_unit_count mismatch at {date}",
        )
        states_by_date[date] = dict(state)
    recomputed["materialization_root"] = list_root(
        D_MATERIALIZATION, [leaf_hash(D_STATE_ROOT, row) for row in checkpoint_rows]
    )

    # time axis
    recomputed_change_dates_root = set_root(D_CHANGE_DATES, boundary)
    _require(
        recomputed_change_dates_root == envelope["time_axis"]["change_dates_root"],
        "change_dates_root mismatch",
    )
    _require(
        envelope["time_axis"]["min_date"] == boundary[0]
        and envelope["time_axis"]["max_date"] == boundary[-1],
        "time_axis min/max do not match committed boundary dates",
    )
    time_scope_value = envelope["time_scope"]
    _require(
        isinstance(time_scope_value, Mapping),
        "experimental writer time_scope must be an object",
    )
    time_scope = cast("Mapping[str, object]", time_scope_value)
    _require(
        set(time_scope) == {"kind", "from", "to"},
        "experimental writer time_scope must carry exactly kind, from, and to",
    )
    _require(time_scope["kind"] == "closed_interval", "experimental writer requires closed_interval")
    _require(
        _is_real_iso_date(time_scope["from"])
        and _is_real_iso_date(time_scope["to"]),
        "time_scope.from and time_scope.to must be real YYYY-MM-DD dates",
    )
    scope_from = cast(str, time_scope["from"])
    scope_to = cast(str, time_scope["to"])
    _require(
        scope_from <= boundary[0] and boundary[-1] <= scope_to,
        "boundary dates outside time_scope",
    )
    interval_end_by_start = dict(_seam_universe_intervals(boundary, scope_to))

    # seam projection rows: payload hashes, family root, projection_root,
    # parentage consistency, universe reconciliation (§5.5)
    # §3.4: recompute projection hashes under the bundle's OWN pinned
    # hash_excluded_members, never a hardcoded table.
    projection_specs = json.loads(
        (bundle_path / artifacts["projection_spec_manifest"]["locator"]).read_text(
            encoding="utf-8"
        )
    )
    registered_seam_spec = _registered_seam_projection_spec(projection_specs)
    seam_excluded = registered_seam_spec["hash_excluded_members"]
    wrapper_rows = _read_jsonl(bundle_path / artifacts["seam_projection_rows"]["locator"])
    # Committed residual ledger, read BEFORE the seam loop: the §5.5
    # certification re-derivation below needs the qualifying-residual
    # population (its root recompute happens further down, unchanged).
    residual_rows = _read_jsonl(bundle_path / artifacts["residual_ledger"]["locator"])
    # This rerootable ledger is independent of the seam rows. Its relation to
    # the rows is internal consistency, not a BOOT-01 C-2 witness.
    finding_rows = _read_jsonl(bundle_path / artifacts["finding_ledger"]["locator"])
    draft_timeline = (
        _draft_timeline_evidence(finding_rows)
        if registered_seam_spec["spec_version"] == "0.5" else None
    )
    if draft_timeline is not None:
        temporal_dates = _timeline_break_boundaries(draft_timeline.breaks)
        temporal_dates.update(
            delta["interval"][member]
            for schedules in draft_timeline.schedules.values()
            for delta in schedules
            for member in ("effective", "expires")
        )
        missing_dates = sorted(
            {day for day in temporal_dates if scope_from <= day <= scope_to} - set(boundary)
        )
        _require(
            not missing_dates,
            f"draft committed time axis omits timeline evidence boundaries {missing_dates}",
        )
    projection_hashes = []
    emitted_universe: set[Tuple[str, str, str]] = set()
    validated_wrapper_statuses: List[str] = []
    for row_number, raw_wrapper in enumerate(wrapper_rows, start=1):
        wrapper = _validated_seam_row_wrapper(
            raw_wrapper,
            row_number=row_number,
        )
        payload = wrapper.payload
        parentage = wrapper.parentage
        interval_start = wrapper.interval[0]
        _require(
            interval_start in interval_end_by_start,
            "seam row universe.interval start is not a committed boundary date",
        )
        # The row's subject, pinned query profile, and complete interval tuple
        # are bound before its status reaches any certification fold. The
        # expected end is derived from the committed boundary list and the
        # declared terminal scope bound, not from the wrapper itself.
        _verify_seam_row_subject_selector_identity(
            payload=payload,
            wrapper=wrapper,
            subject=envelope.get("subject"),
            expected_interval_end=interval_end_by_start[interval_start],
        )
        # Projection identity is a JOINT pin: the payload, portable parentage,
        # and registered family spec must name the same schema + contract
        # version. The spec hash and projection kind are pinned alongside them;
        # no row may select a checker contract through one identity while
        # carrying state authored under another.
        _require(
            parentage["projection_kind"] == "lawvm.provision_state",
            "seam row parentage projection_kind does not name the seam family",
        )
        _require(
            parentage["projection_schema"] == registered_seam_spec["schema"]
            and parentage["projection_spec_version"]
            == registered_seam_spec["spec_version"]
            and parentage["projection_spec_hash"]
            == registered_seam_spec["spec_hash"],
            "seam row parentage projection identity does not match the registered spec",
        )
        _require(
            payload.get("schema") == parentage["projection_schema"]
            and payload.get("spec_version")
            == parentage["projection_spec_version"],
            "seam row payload schema/spec_version does not match its parentage "
            "projection identity",
        )
        # Every committed seam state row passes the SHARED seam codec: the
        # schema/version-keyed status/evidence relations, the API-layer
        # materialization-projection invariant, plus an independent
        # derived_state_hash recompute from the seam spec §3 preimage.
        check_seam_row_state_payload(payload)
        if draft_timeline is not None:
            _verify_draft_timeline_projection(wrapper, draft_timeline)
        status = payload.get("provision_status")
        if status == "expiry_unverified" or (
            status == "timeline_unverified" and draft_timeline is None
        ):
            _require(
                _projection_status_matches_bundle_ledger(
                    payload, finding_rows=finding_rows, residual_rows=residual_rows,
                ),
                "seam row typed blocker does not match its separately "
                "hash-committed bundle-local finding/residual ledger",
            )
        # §5.5 certification label RE-DERIVED from the row's validated seam
        # status through the SAME closed mapping row production uses — the
        # stored wrapper label is admitted to the fold only AFTER exact equality
        # with this re-derived value (a relabelled blocked row would otherwise
        # launder straight into the status algebra).
        try:
            rederived_wrapper_status = certification_status_for_row(
                _seam_hash_member(payload, "provision_status", "payload"),
                row_address=wrapper.address,
                row_interval=wrapper.interval,
                residual_rows=residual_rows,
                row_interval_terminal_closed=interval_start == boundary[-1],
            )
        except BundleSpecError as exc:
            raise BundleSelfCheckError(
                f"seam row status has no §5.5 certification mapping: {exc}"
            ) from exc
        _require(
            wrapper.wrapper_status == rederived_wrapper_status,
            f"seam row certification_status {wrapper.wrapper_status!r} "
            f"does not re-derive from the row's seam status (§5.5 expects "
            f"{rederived_wrapper_status!r})",
        )
        projection_hash = projection_payload_hash(payload, seam_excluded)
        _require(
            parentage["projection_hash"] == projection_hash,
            "parentage projection_hash does not recompute from payload",
        )
        _require(
            parentage["certificate_id"] == envelope["certificate_id"]
            and parentage["certificate_root"] == envelope["certificate_id"],
            "parentage does not reference this certificate",
        )
        projection_hashes.append(projection_hash)
        row_identity = (wrapper.address, wrapper.interval[0], wrapper.interval[1])
        # One row per complete universe identity: a duplicate would vanish
        # in the set while a compensating omission count balances the
        # arithmetic, letting two different state assertions occupy one
        # universe member.
        _require(
            row_identity not in emitted_universe,
            f"duplicate seam row for universe identity {row_identity!r}",
        )
        emitted_universe.add(row_identity)
        # This is the stored label, consumed only after the full row relation
        # checks and exact equality with the independently re-derived status.
        validated_wrapper_statuses.append(wrapper.wrapper_status)
    recomputed_seam_root = set_root(D_PROJECTION_SEAM, projection_hashes)
    _require(
        artifacts["seam_projection_rows"]["root"] == recomputed_seam_root,
        "seam projection root mismatch",
    )
    _require(
        artifacts["dump_projection_rows"] is None
        and artifacts["transition_graph_projection_rows"] is None,
        "experimental writer emits only the seam family",
    )
    recomputed["projection_root"] = leaf_hash(
        D_PROJECTION_ROOT,
        {"seam": recomputed_seam_root, "dump": None, "transition_graph": None},
    )

    # universe reconciliation: row_count + omitted == recomputed universe size
    universe_members: set[Tuple[str, str, str]] = set()
    for start, end in _seam_universe_intervals(boundary, scope_to):
        for addr in states_by_date[start]:
            universe_members.add((addr, start, end))
    coverage_decl = envelope["projection_coverage"]["seam"]
    for count_name in ("row_count", "omitted_row_count", "blocked_row_count"):
        count_value = coverage_decl[count_name]
        # Exact non-negative integers: a negative omission count would
        # balance the coverage arithmetic around a duplicated identity.
        _require(
            type(count_value) is int and count_value >= 0,
            f"projection coverage {count_name} must be an exact non-negative integer",
        )
    _require(
        coverage_decl["row_count"] + coverage_decl["omitted_row_count"] == len(universe_members),
        f"projection coverage mismatch: rows {coverage_decl['row_count']} + omitted "
        f"{coverage_decl['omitted_row_count']} != universe {len(universe_members)}",
    )
    _require(coverage_decl["row_count"] == len(wrapper_rows), "row_count != emitted rows")
    _require(
        len(emitted_universe) == len(wrapper_rows),
        "emitted universe identities are not one-to-one with seam rows",
    )
    _require(
        emitted_universe == universe_members,
        "emitted address/start/end universe differs from recomputed universe",
    )
    _require(
        coverage_decl["blocked_row_count"]
        == sum(1 for s in validated_wrapper_statuses if s == "blocked"),
        "blocked_row_count mismatch",
    )

    # residue + findings (residual rows were read above, before the seam loop)
    recomputed["residual_root"] = set_root(
        D_RESIDUAL_LEDGER, [leaf_hash(D_RESIDUAL_LEDGER, row) for row in residual_rows]
    )
    recomputed["finding_root"] = set_root(
        D_FINDING_LEDGER, [leaf_hash(D_FINDING_LEDGER, row) for row in finding_rows]
    )
    registry = json.loads(
        (bundle_path / artifacts["diagnostic_registry_manifest"]["locator"]).read_text(
            encoding="utf-8"
        )
    )
    registry_rows = registry["rows"]
    registered_codes = frozenset(row["code"] for row in registry_rows)
    registry_by_code = {row["code"]: row for row in registry_rows}

    # ----- BOOT-01: re-derive the disposition matrix from the ENGINE -----
    # The certification fold's defining policy input is the (code x profile ->
    # disposition) matrix. The forge (Pro §2) is: rewrite the registry so a kind
    # that BLOCKS instead permits, recompute every root, ship clean. We close it
    # by RE-DERIVING the matrix from the engine (FINDING_REGISTRY under the
    # PINNED profile fields) and refusing if the committed registry/matrix
    # disagrees — a row's asserted disposition is NEVER trusted.
    profile_manifest_committed = json.loads(
        (bundle_path / artifacts["profile_manifest"]["locator"]).read_text(encoding="utf-8")
    )
    pinned_profile_fields = profile_manifest_committed["engine_profile"]
    engine_matrix = build_disposition_matrix(pinned_profile_fields)
    # NOTE: disposition_matrix_root is committed via the artifacts manifest and
    # inside policy_bindings, NOT as a top-level `roots` member — keep it out of
    # `recomputed` (which is cross-checked key-for-key against `roots`).
    engine_disposition_matrix_root = disposition_matrix_root(engine_matrix)

    committed_matrix_doc = json.loads(
        (bundle_path / artifacts["disposition_matrix_manifest"]["locator"]).read_text(
            encoding="utf-8"
        )
    )
    committed_matrix = committed_matrix_doc["matrix"]
    _require(
        committed_matrix == {code: dict(cells) for code, cells in engine_matrix.items()},
        "committed disposition matrix disagrees with the engine re-derivation "
        "(BOOT-01 forged-registry/matrix: a disposition was edited post-hoc)",
    )

    for row in residual_rows:
        code = row["diagnostic_code"]
        _require(code in registered_codes, f"residual carries unregistered code {code!r}")
        _require(
            row["kind"] in registry_by_code[code]["allowed_residual_kinds"],
            f"residual kind {row['kind']!r} not allowed for code {code!r}",
        )
        # §5.4 + BOOT-01: profile_effect is DERIVED. The cached copy must equal
        # the ENGINE-re-derived disposition (not merely the committed registry
        # row) — so a forged registry row cannot license a softened residual.
        engine_disposition = engine_matrix[code][PROFILE_ID]
        _require(
            row["profile_effect"].get(PROFILE_ID) == engine_disposition,
            f"residual profile_effect for {code!r} disagrees with the engine-derived "
            "disposition (BOOT-01)",
        )
        # BOOT-01 (item B): the registry row may not author a disposition out of
        # step with the engine matrix either.
        _require(
            registry_by_code[code]["profile_disposition"][PROFILE_ID] == engine_disposition,
            f"registry profile_disposition for {code!r} disagrees with the engine "
            "matrix (BOOT-01 forged registry)",
        )
    # §5.6: every blocking finding has a residual recording its disposition.
    residual_finding_refs = {ref for row in residual_rows for ref in row["finding_refs"]}
    for row in finding_rows:
        if row["blocking"]:
            _require(
                row["finding_id"] in residual_finding_refs,
                f"blocking finding {row['diagnostic_code']} has no residual row (§5.6)",
            )

    # coverage roots
    source_unit_rows = _read_jsonl(bundle_path / artifacts["source_unit_coverage"]["locator"])
    potential_op_rows = _read_jsonl(
        bundle_path / artifacts["potential_operation_coverage"]["locator"]
    )
    identity_by_id = {identity["source_artifact_id"]: identity for identity in identities}
    for cov_row in source_unit_rows + potential_op_rows:
        anchor = cov_row["source_anchor"]
        identity = identity_by_id.get(anchor["source_artifact_id"])
        _require(identity is not None, f"coverage anchor names unbundled {anchor['source_artifact_id']}")
        data = (bundle_path / anchor["locator"]).read_bytes()
        start, end = anchor["span"]
        _require(
            anchor["span_unit"] == "byte" and 0 <= start <= end <= len(data),
            "coverage anchor span outside source bytes",
        )
        _require(
            _sha256_rendered(data[start:end]) == anchor["quote_hash"],
            "coverage anchor quote_hash mismatch",
        )
    src_cov_root = set_root(
        D_SOURCE_UNIT_COVERAGE, [leaf_hash(D_SOURCE_UNIT_COVERAGE, r) for r in source_unit_rows]
    )
    op_cov_root = set_root(
        D_POTENTIAL_OP_COVERAGE, [leaf_hash(D_POTENTIAL_OP_COVERAGE, r) for r in potential_op_rows]
    )
    recomputed["coverage_root"] = leaf_hash(
        D_COVERAGE,
        {"source_unit_coverage": src_cov_root, "potential_operation_coverage": op_cov_root},
    )

    # per-stage account subroots (WAIST #9): recompute each stage's subroots FROM
    # its committed rows and re-aggregate. A stage account severed before the
    # dossier (or whose subroot disagrees with its rows) diverges here — the
    # guard-liveness property the StageResult endgame demands.
    stage_account_rows = _read_jsonl(bundle_path / artifacts["stage_accounts"]["locator"])
    recomputed["stage_accounts_root"] = _verify_stage_accounts(stage_account_rows)
    # PART 2 status-contribution recompute (ORCH-2): re-count the #5/#10 BLOCKING
    # per-stage residuals FROM the committed rows so the status recompute below
    # honors them. A broken-ref/dropped-universe-member blocking residual forces
    # `blocked` UNCONDITIONALLY (when a genuine stage-account blocker is present).
    verify_extra_blocking = _committed_stage_blocking_residual_count(stage_account_rows)

    # policy manifest hashes
    for key, domain, envelope_hash in (
        ("profile_manifest", D_STRICT_PROFILE, envelope["profile"]["profile_hash"]),
        (
            "interpretation_policy_manifest",
            D_INTERPRETATION_POLICY,
            envelope["interpretation_policy"]["policy_hash"],
        ),
        ("projection_spec_manifest", D_PROJECTION_SPECS, None),
        ("diagnostic_registry_manifest", D_DIAGNOSTIC_REGISTRY, None),
        ("disposition_matrix_manifest", D_DISPOSITION_MATRIX, None),
        ("policy_bindings_manifest", D_POLICY_BINDINGS, None),
        ("checker_contract_manifest", D_CHECKER_CONTRACT, None),
    ):
        manifest = json.loads(
            (bundle_path / artifacts[key]["locator"]).read_text(encoding="utf-8")
        )
        manifest_hash = leaf_hash(domain, manifest)
        _require(manifest_hash == artifacts[key]["root"], f"{key} root mismatch")
        if envelope_hash is not None:
            _require(manifest_hash == envelope_hash, f"{key} hash != envelope commitment")

    # ----- BOOT-01: policy-bindings binds the REAL committed policy roots -----
    # The policy-bindings object's root is the trust root committed in `roots`.
    # Re-assert that (a) every bound root names the ACTUAL committed manifest
    # root, (b) the disposition_matrix_root it binds is the engine re-derivation,
    # and (c) policy_bindings_root recomputes. A forged policy input that did not
    # also rewrite policy_bindings is caught here; one that did rewrite it changes
    # policy_bindings_root -> certificate_root (caught by the cert-root recompute).
    policy_bindings = json.loads(
        (bundle_path / artifacts["policy_bindings_manifest"]["locator"]).read_text(
            encoding="utf-8"
        )
    )
    _require(
        policy_bindings["diagnostic_registry_root"]
        == artifacts["diagnostic_registry_manifest"]["root"],
        "policy_bindings.diagnostic_registry_root != committed registry root (BOOT-01)",
    )
    _require(
        policy_bindings["profile_manifest_root"] == artifacts["profile_manifest"]["root"],
        "policy_bindings.profile_manifest_root != committed profile root (BOOT-01)",
    )
    _require(
        policy_bindings["disposition_matrix_root"] == engine_disposition_matrix_root,
        "policy_bindings.disposition_matrix_root != engine-derived matrix root (BOOT-01)",
    )
    _require(
        policy_bindings["disposition_matrix_root"]
        == artifacts["disposition_matrix_manifest"]["root"],
        "policy_bindings.disposition_matrix_root != committed matrix manifest root (BOOT-01)",
    )
    _require(
        policy_bindings["source_policy_root"]
        == artifacts["interpretation_policy_manifest"]["root"],
        "policy_bindings.source_policy_root != committed interpretation-policy root (BOOT-01)",
    )
    # DUAL-01 honesty: selection_profile_root is bound absent (no reified
    # selection-profile object) — it must be the explicit null, never a hash.
    _require(
        policy_bindings["selection_profile_root"] is None,
        "policy_bindings.selection_profile_root must be null (no reified object; DUAL-01)",
    )
    recomputed["policy_bindings_root"] = policy_bindings_root(policy_bindings)

    # BOOT-01 (item C-3): certificate_root_profile must name this root set
    # honestly and root_members must equal the ACTUAL committed roots keys, so a
    # reader can never mistake which members certificate_root commits.
    _require(
        envelope.get("certificate_root_profile") == CERTIFICATE_ROOT_PROFILE,
        f"certificate_root_profile {envelope.get('certificate_root_profile')!r} != "
        f"{CERTIFICATE_ROOT_PROFILE!r} (BOOT-01 item C-3)",
    )
    _require(
        envelope.get("root_members") == sorted(roots),
        "root_members does not match the actual committed roots keys (BOOT-01 item C-3)",
    )

    # ----- BOOT-01 (Pro §8 item C) writer-refusal gate -----
    # A clean certificate is FORBIDDEN if any residual blocks under the engine
    # re-derived disposition. We do NOT trust a row's asserted profile_effect:
    # the disposition comes from `engine_matrix`. This re-derives the §5.2 fold's
    # blocking arm from the pinned policy inputs, so a forged registry that
    # softened a real blocker to clean is refused here even before the status
    # recompute.
    if envelope["certificate_status"] == "clean":
        for row in residual_rows:
            code = row["diagnostic_code"]
            if engine_matrix.get(code, {}).get(PROFILE_ID) == "blocks":
                raise BundleSelfCheckError(
                    f"clean certificate carries residual {code!r} that BLOCKS under the "
                    "engine-derived disposition (BOOT-01 writer-refusal)"
                )
    # A blocked certificate must cite at least one blocking WITNESS
    # (item C-2): a blocking residual kind or an additive stage-contributed
    # blocker that does not fold into the flat ledger. Projection rows cannot
    # satisfy C-2: their finding/residual matches are bundle-local inclusion
    # consistency only until the §7.2 family verifier supplies an independent
    # derivation boundary.
    if envelope["certificate_status"] == "blocked":
        cites_blocking = any(
            engine_matrix.get(row["diagnostic_code"], {}).get(PROFILE_ID) == "blocks"
            or row["diagnostic_code"] not in registered_codes
            for row in residual_rows
        )
        _require(
            cites_blocking
            or verify_extra_blocking > 0,
            "blocked certificate cites no blocking residual kind or stage "
            "blocker (projection rows are unavailable for BOOT-01 item C-2)",
        )

    # envelope root members vs recomputed
    for name, value in recomputed.items():
        _require(
            roots[name] == value,
            f"envelope root {name} = {roots[name]} but artifacts recompute to {value}",
        )
    # manifest roots must equal the corresponding roots members where both exist (§4)
    for key, root_name in (
        ("source_bundle", "source_bundle_root"),
        ("base_tree", "base_tree_root"),
        ("certified_tree_transition_trace", "certified_tree_transition_root"),
        ("content_blobs", "content_blobs_root"),
        ("materialization_index", "materialization_root"),
        ("residual_ledger", "residual_root"),
        ("finding_ledger", "finding_root"),
        ("stage_accounts", "stage_accounts_root"),
        ("apply_outcome_consistency", "apply_outcome_consistency_root"),
    ):
        _require(artifacts[key]["root"] == roots[root_name], f"artifacts.{key}.root != roots.{root_name}")

    # status algebra recompute (§5.2) and summary counts (§5.6)
    recomputed_status = compute_certificate_status(
        residual_rows=residual_rows,
        certification_statuses=validated_wrapper_statuses,
        registered_codes=registered_codes,
        extra_blocking_residual_count=verify_extra_blocking,
    )
    _require(
        recomputed_status == envelope["certificate_status"],
        f"certificate_status {envelope['certificate_status']!r} != recomputed {recomputed_status!r}",
    )
    summary = envelope["residual_summary"]
    counts = {"blocks": 0, "qualifies": 0, "permits": 0}
    by_kind: Dict[str, int] = {}
    for row in residual_rows:
        counts[residual_effect(row, PROFILE_ID)] += 1
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
    _require(
        summary["blocking_count"] == counts["blocks"]
        and summary["qualified_count"] == counts["qualifies"]
        and summary["observation_count"] == counts["permits"]
        and summary["frontier_count"] == by_kind.get("manual_frontier", 0)
        and summary["by_kind"] == dict(sorted(by_kind.items())),
        "residual_summary counts do not recompute from the residual ledger",
    )

    # certificate_root over envelope minus certificate_id (§3.3)
    envelope_without_id = {k: v for k, v in envelope.items() if k != "certificate_id"}
    certificate_root = leaf_hash(D_CERT_ROOT, envelope_without_id)
    _require(
        certificate_root == envelope["certificate_id"],
        "certificate_id does not recompute from envelope minus certificate_id",
    )
    recomputed["certificate_root"] = certificate_root
    return recomputed


# ---------------------------------------------------------------------------
# CLI entry (EXPERIMENTAL)
# ---------------------------------------------------------------------------


def main(args: Any) -> None:
    statute = getattr(args, "statute", None) or "482/2024"
    out = getattr(args, "out", None)
    granularity = getattr(args, "granularity", DEFAULT_GRANULARITY) or DEFAULT_GRANULARITY
    if not out:
        print("error: --out is required", flush=True)
        raise SystemExit(2)
    result = build_certificate_bundle(
        statute,
        out,
        granularity=granularity,
        quiet=False,
        graph_store_root=getattr(args, "graph_store_root", None),
    )
    print("", flush=True)
    print("  EXPERIMENTAL schema-pressure fixture — NOT a publicly checked certificate.", flush=True)
    print("  Independent L3 and envelope checker models are test evidence only.", flush=True)
    print("  No maintained production admission or §7.2 family verification exists;", flush=True)
    print("  do not publish or present as a verified claim.", flush=True)
    print("", flush=True)
    print(f"  statute:            {result.statute_id}  ({result.title})", flush=True)
    print(f"  bundle dir:         {result.bundle_dir}", flush=True)
    print(f"  certificate_id:     {result.certificate_id}", flush=True)
    print(f"  build_id:           {result.build_id}", flush=True)
    print(f"  certificate_status: {result.certificate_status}", flush=True)
    print(f"  boundary dates:     {', '.join(result.boundary_dates)}", flush=True)
    print(f"  transitions:        {result.transition_count}", flush=True)
    print(f"  seam rows:          {result.seam_row_count}", flush=True)
    print(f"  residuals:          {result.residual_count}", flush=True)
    print(f"  findings:           {result.finding_count}", flush=True)
    for name, value in result.roots.items():
        print(f"  {name}: {value}", flush=True)
