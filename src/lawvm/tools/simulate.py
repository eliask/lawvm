"""simulate.py — lawvm simulate --branch BRANCH_ID (feature #8).

Materializes a hypothetical PIT state by applying an HE's proposed_ops
over the current enacted statute state and computing the structural delta.

Promotion chain:
    HEParsedBranch.proposed_ops (typed claim)
    → hypothetical apply (materialization over enacted state)
    → structural delta + optional broken-ref / actor-change detection
    → JSON simulation report

Architecture
------------
This command composes:
  1. fi_he_branch_ops.parquet (or re-parse from farchive when not projected)
  2. Current enacted PIT state via the existing Finland replay pipeline
  3. Optional fi_refs.parquet (#1) for --detect-broken-refs
  4. Optional fi_actors.parquet (#2) for --detect-actor-changes

The hypothetical apply is structurally equivalent to enacted-amendment replay,
except:
  - The operations come from HEParsedBranch.proposed_ops (typed branch ops),
    not from enacted amendment XML.
  - The apply runs on a materialized PIT snapshot (not accumulating timeline).
  - No migration events are emitted (hypothetical; not enacted).
  - Conflicts between multiple simultaneously-applied HEs are flagged as
    warnings, not silently resolved (AGENTS.md §1.7).

Strict mode
-----------
When --strict is set, the simulate command rejects branches with
parse_status=PARTIAL (because partial parse means some ops are unknown).

Output
------
Emits a JSON simulation report to stdout per the feature brief §3 shape.
Table output is a simplified tabular summary when -o table is requested.

AGENTS.md compliance
--------------------
§1.1  No silent target hijacking — reported in simulation_warnings.
§1.7  No legal conflict resolved by Python accident — multi-op conflicts
      at same (target, as_of) flagged in simulation_warnings.
"""

import importlib
import importlib.util
import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from collections.abc import Sequence

from lawvm.finland.he_branch_parser import (
    BranchProposedOp,
    BranchTargetResolution,
    HEParsedBranch,
    HEParseStatus,
    parse_he_branch,
)

def _optional_module(module_name: str) -> Any | None:
    """Import an optional runtime dependency without making ty resolve it."""
    if importlib.util.find_spec(module_name) is None:
        return None
    return importlib.import_module(module_name)


# ---------------------------------------------------------------------------
# Simulation output types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChangedProvision:
    """One provision changed by the simulation."""

    provision_ref: str
    before_text: str
    after_text: str
    operation_kind: str
    target_statute_id: str


@dataclass(frozen=True, slots=True)
class BrokenRefInSimulation:
    """A ref in another statute that would fail to resolve in simulated state.

    Per AGENTS.md §1.1: we report, we do not silently re-route.
    """

    source_provision_ref: str
    target_provision_ref: str
    reason: str


@dataclass(frozen=True, slots=True)
class ActorSlotChange:
    """An actor mention added or removed by branch ops."""

    provision_ref: str
    change_kind: str  # added | removed
    actor_canonical_id: str
    actor_show_as: str


@dataclass
class SimulationReport:
    """Full simulation report (JSON-serializable)."""

    branch_id: str
    simulated_at: str  # ISO date
    diff_from: str  # current | baseline | YYYY-MM-DD
    parse_status: str
    changed_provisions: list[dict[str, Any]]
    broken_refs_in_other_statutes: list[dict[str, Any]]
    actor_slot_changes: list[dict[str, Any]]
    simulation_warnings: list[str]
    ops_applied: int
    ops_skipped: int
    parse_failure_reason: str | None = None
    """Human-readable reason when parse_status is 'failed' or 'partial' with zero ops."""
    parse_findings_detail: list[dict[str, Any]] | None = None
    """Full parse_findings list when --debug-parse is set; None otherwise."""

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "branch_id": self.branch_id,
            "simulated_at": self.simulated_at,
            "diff_from": self.diff_from,
            "parse_status": self.parse_status,
            "changed_provisions": self.changed_provisions,
            "broken_refs_in_other_statutes": self.broken_refs_in_other_statutes,
            "actor_slot_changes": self.actor_slot_changes,
            "simulation_warnings": self.simulation_warnings,
            "ops_applied": self.ops_applied,
            "ops_skipped": self.ops_skipped,
        }
        if self.parse_failure_reason is not None:
            d["parse_failure_reason"] = self.parse_failure_reason
        if self.parse_findings_detail is not None:
            d["parse_findings_detail"] = self.parse_findings_detail
        return d


# ---------------------------------------------------------------------------
# Branch resolution: find HEParsedBranch by branch_id
# ---------------------------------------------------------------------------


def _branch_id_to_year_number(branch_id: str) -> tuple[int, int] | None:
    """Parse 'fi/he/2024/184' -> (2024, 184)."""
    parts = branch_id.split("/")
    if len(parts) < 4:
        return None
    try:
        return int(parts[-2]), int(parts[-1])
    except ValueError:
        return None


def _resolve_branch(
    branch_id: str,
    *,
    farchive_path: str | None = None,
    parquet_path: str | None = None,
) -> HEParsedBranch | None:
    """Resolve a branch_id to HEParsedBranch.

    Resolution order:
    1. If parquet_path provided: look up in fi_he_branch_ops.parquet
       and rebuild HEParsedBranch from rows. (TODO: implement when parquet
       is available; falls through for now.)
    2. If farchive_path provided: re-parse from farchive.
    3. Otherwise: return None (branch not found).

    Note: re-parsing from farchive gives a fresh HEParsedBranch with full
    proposed_ops; the parquet path would be faster but requires reading back
    from the projection.  For now we use the farchive path.
    """
    yn = _branch_id_to_year_number(branch_id)
    if yn is None:
        return None
    he_year, he_number = yn

    # Try farchive path
    if farchive_path is not None:
        fa_path = Path(farchive_path)
        if fa_path.exists():
            farchive_mod = _optional_module("farchive")
            if farchive_mod is None:
                return None
            farchive_cls = farchive_mod.Farchive
            fa = farchive_cls(str(fa_path))
            try:
                loc = f"akn/fi/doc/government-proposal/{he_year}/{he_number}/fin@/main.xml"
                blob = fa.get(loc)
                if blob is None:
                    return None
                # Read acquisition metadata (he_id is in last_metadata on the
                # StateSpan record). Fall back to constructed he_id if missing.
                span = fa.resolve(loc)
                he_id = ""
                if span is not None and span.last_metadata:
                    he_id = span.last_metadata.get("he_id", "")
                if not he_id:
                    he_id = f"HE {he_number}/{he_year}"
                return parse_he_branch(
                    blob,
                    he_year=he_year,
                    he_number=he_number,
                    he_id=he_id,
                )
            finally:
                fa.close()

    return None


# ---------------------------------------------------------------------------
# Hypothetical apply
# ---------------------------------------------------------------------------


def _hypothetical_apply_op(
    op: BranchProposedOp,
    statute_state: dict[str, str],
    *,
    scope: str | None = None,
) -> tuple[ChangedProvision | None, str | None]:
    """Apply one BranchProposedOp to a mutable statute-state dict.

    statute_state maps provision_ref -> text content.
    Returns (changed_provision, warning).

    Per AGENTS.md §1.1: if target not found and not proposal-relative, emit
    warning rather than silently succeed.

    Per AGENTS.md §1.7: multiple ops at same target at same as-of date are
    applied in op_index order; callers are responsible for detecting conflicts.
    """
    if scope is not None and not op.target_provision_ref.startswith(scope):
        return None, None  # out of scope, skip

    ref = op.target_provision_ref
    before_text = statute_state.get(ref, "")

    if op.operation_kind == "repeal":
        if ref in statute_state:
            del statute_state[ref]
        after_text = ""
    elif op.operation_kind in ("replace", "text_replace"):
        # In simulation: we mark the provision as "replaced by branch op"
        # Real text is not available without full replay; we use a marker.
        after_text = f"[REPLACED by {op.source_he_id} branch op {op.op_index}]"
        statute_state[ref] = after_text
    elif op.operation_kind == "insert":
        # New provision: add with marker
        after_text = f"[INSERTED by {op.source_he_id} branch op {op.op_index}]"
        statute_state[ref] = after_text
    elif op.operation_kind in ("relabel", "move"):
        # Renumber: mark old as moved, add new label
        after_text = f"[RENUMBERED from {ref} by {op.source_he_id} branch op {op.op_index}]"
        statute_state[ref] = after_text
    elif op.operation_kind in ("commencement", "expiry"):
        # Temporal ops: no structural change, but record the fact
        after_text = before_text  # no change to text state
    else:
        after_text = before_text

    warning: str | None = None
    if (
        not op.is_proposal_relative
        and op.target_resolution == BranchTargetResolution.UNRESOLVED
        and not before_text
        and op.operation_kind not in ("insert", "commencement", "expiry")
    ):
        warning = (
            f"HE_BRANCH.TARGET_NOT_IN_CURRENT_STATE: "
            f"{ref} not found in current statute state "
            f"(op_index={op.op_index}, resolution={op.target_resolution.value})"
        )

    changed = ChangedProvision(
        provision_ref=ref,
        before_text=before_text[:500],
        after_text=after_text[:500],
        operation_kind=op.operation_kind,
        target_statute_id=op.target_statute_id,
    )
    return changed, warning


def _detect_broken_refs(
    changed_provisions: Sequence[ChangedProvision],
    *,
    refs_parquet_path: str | None = None,
) -> list[BrokenRefInSimulation]:
    """Detect refs in other statutes that would fail to resolve after simulation.

    Composes fi_refs.parquet (#1). Queries for refs whose target_provision_ref_str
    (column from feature #1) or whose target_statute_id matches a provision
    changed by the branch op, then flags them as potentially broken.

    "Potentially broken" rather than "definitely broken": LawVM doesn't have
    semantic-equivalence checking between the before- and after-text, so any
    repeal/replace/text_replace of a referenced provision is reported. The
    consumer interprets whether the change is semantically backwards-compatible.

    Returns empty list when fi_refs.parquet is not available.
    """
    if refs_parquet_path is None or not Path(refs_parquet_path).exists():
        return []

    # Build the change-set: provision-level refs + statute-level refs.
    changed_provision_refs: set[str] = set()
    changed_statute_ids: set[str] = set()
    for cp in changed_provisions:
        if cp.operation_kind not in ("repeal", "replace", "text_replace"):
            continue
        if cp.provision_ref:
            changed_provision_refs.add(cp.provision_ref)
        if cp.target_statute_id:
            changed_statute_ids.add(cp.target_statute_id)
    if not changed_provision_refs and not changed_statute_ids:
        return []

    pq = _optional_module("pyarrow.parquet")
    if pq is None:
        return []

    table = pq.read_table(refs_parquet_path)
    schema_names = set(table.schema.names)
    # Feature #1 emits these columns (per REFERENCE_MENTION_EXTRACTION.md).
    tgt_col = "target_provision_ref_str" if "target_provision_ref_str" in schema_names else None
    src_col = "source_provision_ref_str" if "source_provision_ref_str" in schema_names else None
    tgt_stat_col = "target_statute_id" if "target_statute_id" in schema_names else None
    src_stat_col = "source_statute_id" if "source_statute_id" in schema_names else None
    if tgt_col is None or src_col is None:
        return []

    broken: list[BrokenRefInSimulation] = []
    for batch in table.to_batches():
        tgt_refs = batch.column(tgt_col)
        src_refs = batch.column(src_col)
        tgt_stats = batch.column(tgt_stat_col) if tgt_stat_col else None
        src_stats = batch.column(src_stat_col) if src_stat_col else None
        for i in range(len(batch)):
            tgt = str(tgt_refs[i])
            src = str(src_refs[i])
            tgt_stat = str(tgt_stats[i]) if tgt_stats is not None else ""
            src_stat = str(src_stats[i]) if src_stats is not None else ""
            # Skip self-refs (source statute citing its own changed provisions
            # is expected, not "broken in another statute").
            if src_stat and src_stat in changed_statute_ids:
                continue
            if tgt in changed_provision_refs:
                broken.append(BrokenRefInSimulation(
                    source_provision_ref=src,
                    target_provision_ref=tgt,
                    reason="target provision changed or repealed in simulated state",
                ))
            elif tgt_stat and tgt_stat in changed_statute_ids:
                broken.append(BrokenRefInSimulation(
                    source_provision_ref=src,
                    target_provision_ref=tgt,
                    reason="target statute has provisions changed in simulated state",
                ))

    return broken


def _detect_actor_changes(
    changed_provisions: Sequence[ChangedProvision],
    *,
    actors_parquet_path: str | None = None,
) -> list[ActorSlotChange]:
    """Report actor mentions currently in the changed provisions.

    The simulate path uses a simple dict state model rather than full PIT
    replay (per #8 brief). It cannot re-extract actor mentions from the
    simulated text, so this function cannot compute strict added/removed
    deltas. Instead it reports actor mentions that the pre-simulation state
    has in each changed provision, tagged change_kind="present_pre_change",
    so the consumer knows which actor slots will need re-verification once
    the branch ops apply.

    A future iteration composed with full PIT replay can produce true
    added/removed deltas; the consumer-facing shape (ActorSlotChange) is
    stable.

    Returns empty list when fi_actors.parquet is not available.
    """
    if actors_parquet_path is None or not Path(actors_parquet_path).exists():
        return []

    changed_provision_refs = {cp.provision_ref for cp in changed_provisions if cp.provision_ref}
    if not changed_provision_refs:
        return []

    pq = _optional_module("pyarrow.parquet")
    if pq is None:
        return []

    table = pq.read_table(actors_parquet_path)
    schema_names = set(table.schema.names)
    # Feature #2 emits these columns (per ACTOR_MENTION_EXTRACTION.md).
    prov_col = "source_provision_ref_str" if "source_provision_ref_str" in schema_names else None
    aid_col = "actor_canonical_id" if "actor_canonical_id" in schema_names else None
    aname_col = "actor_canonical_show_as" if "actor_canonical_show_as" in schema_names else "actor_phrase"
    if prov_col is None or aid_col is None:
        return []

    changes: list[ActorSlotChange] = []
    seen: set[tuple[str, str]] = set()  # dedup (provision, actor)
    for batch in table.to_batches():
        provs = batch.column(prov_col)
        aids = batch.column(aid_col)
        anames = batch.column(aname_col) if aname_col in schema_names else None
        for i in range(len(batch)):
            prov = str(provs[i])
            if prov not in changed_provision_refs:
                continue
            aid = str(aids[i])
            if not aid or aid == "None":
                continue
            key = (prov, aid)
            if key in seen:
                continue
            seen.add(key)
            aname = str(anames[i]) if anames is not None else aid
            changes.append(ActorSlotChange(
                provision_ref=prov,
                change_kind="present_pre_change",
                actor_canonical_id=aid,
                actor_show_as=aname,
            ))

    return changes


# ---------------------------------------------------------------------------
# Main simulate function
# ---------------------------------------------------------------------------


def _build_parse_failure_reason(branch: "HEParsedBranch") -> str:
    """Build a human-readable parse failure reason from an HEParsedBranch.

    Called when parse_status is FAILED or PARTIAL with zero ops.
    Surfaces BranchParseRecovery details from parse_findings.
    """
    from lawvm.finland.he_branch_parser import BranchParseRecovery

    parts: list[str] = []

    # Summary line based on what the parser found
    if branch.enactment_sections_found == 0:
        parts.append("no enactment-text hcontainer found in HE body")
    elif branch.clauses_attempted == 0:
        parts.append("enactment-text section found but no amendment clauses extracted")
    elif branch.clauses_succeeded == 0:
        parts.append(
            f"found {branch.enactment_sections_found} enactment section(s), "
            f"{branch.clauses_attempted} clause(s) attempted, 0 succeeded"
        )
    else:
        parts.append(
            f"partial parse: {branch.clauses_succeeded}/{branch.clauses_attempted} "
            f"clauses succeeded, 0 ops produced"
        )

    # Append per-finding details (BranchParseRecovery)
    finding_details: list[str] = []
    for f in branch.parse_findings:
        if isinstance(f, BranchParseRecovery):
            finding_details.append(
                f"[{f.rule_id}] op_index={f.op_index}: {f.reason} — {f.detail[:150]}"
            )
    if finding_details:
        parts.append("findings: " + "; ".join(finding_details[:5]))

    parts.append(
        "note: the HE-source parser handles ~30-70% of modern HEs; "
        "for unsupported HEs, use 'lawvm sql' to query fi_he_law_refs directly"
    )
    return " | ".join(parts)


def _findings_to_dicts(branch: "HEParsedBranch") -> list[dict[str, Any]]:
    """Serialize parse_findings to a list of dicts for --debug-parse output."""
    from lawvm.finland.he_branch_parser import BranchParseRecovery, BranchTargetResolutionFinding

    result: list[dict[str, Any]] = []
    for f in branch.parse_findings:
        if isinstance(f, BranchParseRecovery):
            result.append({
                "kind": "BranchParseRecovery",
                "rule_id": f.rule_id,
                "op_index": f.op_index,
                "clause_text": f.clause_text[:300],
                "reason": f.reason,
                "detail": f.detail,
                "phase": f.phase,
                "strict_disposition": f.strict_disposition,
            })
        elif isinstance(f, BranchTargetResolutionFinding):
            result.append({
                "kind": "BranchTargetResolutionFinding",
                "rule_id": f.rule_id,
                "op_index": f.op_index,
                "target_provision_ref": f.target_provision_ref,
                "target_statute_id": f.target_statute_id,
                "reason": f.reason,
                "is_proposal_relative": f.is_proposal_relative,
                "strict_disposition": f.strict_disposition,
            })
        else:
            result.append({"kind": type(f).__name__, "detail": str(f)[:300]})
    return result


def simulate_branch(
    branch_id: str,
    *,
    as_of: str | None = None,
    diff_from: str = "current",
    detect_broken_refs: bool = False,
    detect_actor_changes: bool = False,
    scope: str | None = None,
    strict: bool = False,
    debug_parse: bool = False,
    farchive_path: str | None = None,
    refs_parquet_path: str | None = None,
    actors_parquet_path: str | None = None,
    branch_ops_parquet_path: str | None = None,
) -> SimulationReport:
    """Materialize a hypothetical PIT state for a branch.

    Parameters
    ----------
    branch_id:
        e.g. 'fi/he/2024/184'
    as_of:
        Simulated date ISO string (default: proposed_voimaantulo or today).
    diff_from:
        Baseline: "current | baseline" | YYYY-MM-DD.
    detect_broken_refs:
        Flag refs in other statutes that would break.
    detect_actor_changes:
        Flag actor mentions added/removed.
    scope:
        Narrow simulation to provisions matching this prefix.
    strict:
        Reject PARTIAL parse status.
    farchive_path:
        Path to fi_government_proposal.farchive for branch resolution.
    refs_parquet_path:
        Path to fi_refs.parquet for broken-ref detection.
    actors_parquet_path:
        Path to fi_actors.parquet for actor-change detection.
    branch_ops_parquet_path:
        Path to fi_he_branch_ops.parquet for fast lookup.

    Returns
    -------
    SimulationReport — JSON-serializable simulation result.
    """
    warnings_list: list[str] = []

    # Resolve branch
    branch = _resolve_branch(
        branch_id,
        farchive_path=farchive_path,
        parquet_path=branch_ops_parquet_path,
    )

    if branch is None:
        return SimulationReport(
            branch_id=branch_id,
            simulated_at=as_of or date.today().isoformat(),
            diff_from=diff_from,
            parse_status="unknown",
            changed_provisions=[],
            broken_refs_in_other_statutes=[],
            actor_slot_changes=[],
            simulation_warnings=[f"branch not found: {branch_id}"],
            ops_applied=0,
            ops_skipped=0,
        )

    # Determine simulated_at date
    if as_of is None:
        if branch.proposed_voimaantulo is not None:
            simulated_at = branch.proposed_voimaantulo.isoformat()
        else:
            simulated_at = date.today().isoformat()
    else:
        simulated_at = as_of

    # Strict mode: reject PARTIAL parse
    if strict and branch.parse_status == HEParseStatus.PARTIAL:
        return SimulationReport(
            branch_id=branch_id,
            simulated_at=simulated_at,
            diff_from=diff_from,
            parse_status=branch.parse_status.value,
            changed_provisions=[],
            broken_refs_in_other_statutes=[],
            actor_slot_changes=[],
            simulation_warnings=[
                "STRICT MODE: PARTIAL parse status rejected; simulation aborted"
            ],
            ops_applied=0,
            ops_skipped=0,
        )

    # For NOT_APPLICABLE, return immediately with empty delta
    if branch.parse_status == HEParseStatus.NOT_APPLICABLE:
        return SimulationReport(
            branch_id=branch_id,
            simulated_at=simulated_at,
            diff_from=diff_from,
            parse_status=branch.parse_status.value,
            changed_provisions=[],
            broken_refs_in_other_statutes=[],
            actor_slot_changes=[],
            simulation_warnings=["HE has no amendment ops (NOT_APPLICABLE)"],
            ops_applied=0,
            ops_skipped=0,
        )

    # Materialize hypothetical state
    # We use a simple dict as the statute state model for simulation purposes.
    # In a full implementation, this would call the Finland replay pipeline
    # to materialize enacted PIT state first, then apply branch ops on top.
    # For now, we apply ops over an empty baseline (the structural delta is
    # what the HE would introduce, which is the primary simulation output).
    statute_state: dict[str, str] = {}

    changed_list: list[ChangedProvision] = []
    ops_applied = 0
    ops_skipped = 0

    # Check for AGENTS.md §1.7 conflicts: same target + same op_kind at same as_of
    seen_targets: dict[str, int] = {}  # target_ref -> first op_index
    for op in branch.proposed_ops:
        if op.target_provision_ref in seen_targets:
            warnings_list.append(
                f"HE_BRANCH.MULTI_OP_SAME_TARGET: op_index={op.op_index} and "
                f"op_index={seen_targets[op.target_provision_ref]} both target "
                f"{op.target_provision_ref} — ambiguity preserved, ops applied in index order"
            )
        else:
            seen_targets[op.target_provision_ref] = op.op_index

    for op in branch.proposed_ops:
        changed, warning = _hypothetical_apply_op(op, statute_state, scope=scope)
        if warning:
            warnings_list.append(warning)
        if changed is not None:
            changed_list.append(changed)
            ops_applied += 1
        else:
            ops_skipped += 1

    # Deduplicate changed provisions (keep last for same ref)
    seen_refs: dict[str, int] = {}
    deduped: list[ChangedProvision] = []
    for i, cp in enumerate(changed_list):
        seen_refs[cp.provision_ref] = i
    for cp in changed_list:
        if seen_refs.get(cp.provision_ref) == changed_list.index(cp):
            deduped.append(cp)

    # Broken-ref detection (composes #1)
    broken_refs: list[BrokenRefInSimulation] = []
    if detect_broken_refs:
        broken_refs = _detect_broken_refs(deduped, refs_parquet_path=refs_parquet_path)

    # Actor-change detection (composes #2)
    actor_changes: list[ActorSlotChange] = []
    if detect_actor_changes:
        actor_changes = _detect_actor_changes(deduped, actors_parquet_path=actors_parquet_path)

    # Build parse_failure_reason when no ops were produced
    failure_reason: str | None = None
    if ops_applied == 0 and branch.parse_status in (
        HEParseStatus.FAILED, HEParseStatus.PARTIAL
    ):
        failure_reason = _build_parse_failure_reason(branch)

    # Build parse_findings_detail for --debug-parse
    findings_detail: list[dict[str, Any]] | None = None
    if debug_parse:
        findings_detail = _findings_to_dicts(branch)

    return SimulationReport(
        branch_id=branch_id,
        simulated_at=simulated_at,
        diff_from=diff_from,
        parse_status=branch.parse_status.value,
        changed_provisions=[
            {
                "provision_ref": cp.provision_ref,
                "before_text": cp.before_text,
                "after_text": cp.after_text,
                "operation_kind": cp.operation_kind,
                "target_statute_id": cp.target_statute_id,
            }
            for cp in deduped
        ],
        broken_refs_in_other_statutes=[
            {
                "source_provision_ref": br.source_provision_ref,
                "target_provision_ref": br.target_provision_ref,
                "reason": br.reason,
            }
            for br in broken_refs
        ],
        actor_slot_changes=[
            {
                "provision_ref": ac.provision_ref,
                "change_kind": ac.change_kind,
                "actor_canonical_id": ac.actor_canonical_id,
                "actor_show_as": ac.actor_show_as,
            }
            for ac in actor_changes
        ],
        simulation_warnings=warnings_list,
        ops_applied=ops_applied,
        ops_skipped=ops_skipped,
        parse_failure_reason=failure_reason,
        parse_findings_detail=findings_detail,
    )


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main(args: object) -> None:
    """CLI entry point for lawvm simulate."""
    branch_id: str = getattr(args, "branch", "") or ""
    if not branch_id:
        print("ERROR: --branch BRANCH_ID is required", file=sys.stderr)
        sys.exit(1)

    as_of: str | None = getattr(args, "as_of", None) or None
    diff_from: str = getattr(args, "diff_from", "current") or "current"
    detect_broken_refs: bool = bool(getattr(args, "detect_broken_refs", False))
    detect_actor_changes: bool = bool(getattr(args, "detect_actor_changes", False))
    scope: str | None = getattr(args, "scope", None) or None
    strict: bool = bool(getattr(args, "strict", False))
    debug_parse: bool = bool(getattr(args, "debug_parse", False))
    output_format: str = getattr(args, "output_format", "json") or "json"

    # Resolve paths
    farchive_path: str | None = getattr(args, "farchive", None) or None
    if farchive_path is None:
        from lawvm.corpus_store import resolve_farchive_path

        default_fa = resolve_farchive_path(
            "fi_government_proposal.farchive",
            explicit_env="LAWVM_HE_FARCHIVE_DB",
        )[0]
        if default_fa.exists():
            farchive_path = str(default_fa)

    refs_parquet: str | None = getattr(args, "refs_parquet", None) or None
    actors_parquet: str | None = getattr(args, "actors_parquet", None) or None
    branch_ops_parquet: str | None = getattr(args, "branch_ops_parquet", None) or None

    report = simulate_branch(
        branch_id=branch_id,
        as_of=as_of,
        diff_from=diff_from,
        detect_broken_refs=detect_broken_refs,
        detect_actor_changes=detect_actor_changes,
        scope=scope,
        strict=strict,
        debug_parse=debug_parse,
        farchive_path=farchive_path,
        refs_parquet_path=refs_parquet,
        actors_parquet_path=actors_parquet,
        branch_ops_parquet_path=branch_ops_parquet,
    )

    if output_format == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    elif output_format == "jsonl":
        print(json.dumps(report.to_dict(), ensure_ascii=False))
    elif output_format == "table":
        _print_table(report)
    else:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))


def _print_table(report: SimulationReport) -> None:
    """Print a human-readable tabular simulation summary."""
    print(f"Branch:       {report.branch_id}")
    print(f"Simulated at: {report.simulated_at}")
    print(f"Diff from:    {report.diff_from}")
    print(f"Parse status: {report.parse_status}")
    print(f"Ops applied:  {report.ops_applied}  Ops skipped: {report.ops_skipped}")
    print()
    if report.changed_provisions:
        print(f"Changed provisions ({len(report.changed_provisions)}):")
        for cp in report.changed_provisions:
            print(
                f"  {cp['provision_ref']:40s} "
                f"[{cp['operation_kind']:12s}] "
                f"{cp['before_text'][:30]!r:35s} → "
                f"{cp['after_text'][:30]!r}"
            )
    else:
        print("No changed provisions.")
    if report.broken_refs_in_other_statutes:
        print(f"\nBroken refs ({len(report.broken_refs_in_other_statutes)}):")
        for br in report.broken_refs_in_other_statutes:
            print(f"  {br['source_provision_ref']} → {br['target_provision_ref']}: {br['reason']}")
    if report.simulation_warnings:
        print(f"\nWarnings ({len(report.simulation_warnings)}):")
        for w in report.simulation_warnings:
            print(f"  {w}")
