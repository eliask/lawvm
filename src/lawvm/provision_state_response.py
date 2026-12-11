"""Stable provision-state seam surface for point-in-time consumers."""

import asyncio
import datetime as dt
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, TextIO, TYPE_CHECKING, get_args
from collections.abc import Callable, Mapping

from lawvm.corpus_store import statute_url
from lawvm.core.effect_lifecycle import legal_address_wire
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    version_source_grouping_key,
)
from lawvm.core.ir_helpers import irnode_content_hash, irnode_to_text
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.source_locator import SourceLocator
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.statute_validity import (
    VALIDITY_ACCOUNT_CONFLICT,
    VALIDITY_ACCOUNT_INVALID,
    StatuteValidityAccount,
    StatuteValidityBound,
    ValidityDisposition,
    ValiditySubjectState,
    is_expired_at,
)
from lawvm.core.statute_validity_checker import check_statute_validity_account
from lawvm.core.temporal_scheduler import TemporalScheduleDelta
from lawvm.core.timeline import materialize_pit_ex
from lawvm.core.timeline_addresses import _iter_statute_nodes_with_address, iter_flattened_addressed_descendants
from lawvm.core.timeline_lineage import lineage_address_chain
from lawvm.core.timeline_selection import (
    VersionSelectionCoverage,
    VersionSelectionResult,
    eligible,
    select_active_version_ex,
)
from lawvm.core.timeline_selection import content_is_repeal_placeholder
from lawvm.core.stage_result import Residual
from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount
from lawvm.core.timeline_results import (
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
    MaterializationAccount,
    MaterializationCoverage,
    MaterializationResult,
    MaterializationStatus,
    TimelineAbsenceAdmissionContext,
    TimelineInfluenceActivation,
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    TimelineIssue,
    TimelineRequiredEffectInfluenceAccount,
    classify_timeline_required_effect_influence_account,
)
from lawvm.core.tree_ops import resolve as resolve_tree
from lawvm.roman import arabic_to_roman
from lawvm.timeline_integrity import (
    TimelineBreak,
    break_governs_as_of,
    break_matches_address,
    sorted_breaks,
    timeline_breaks_from_findings,
)

if TYPE_CHECKING:
    from lawvm.core.timeline_occurrence import TimelineProducedVersionRow
    from lawvm.finland.checked_permanent_section_read import (
        _BoundOutsidePermanentSectionProfile,
        _CheckedOriginalCommencementAbsence,
        _CheckedPermanentSectionMiss,
    )
    from lawvm.finland.fixed_term_expiry import FixedTermExtraction
    from lawvm.finland.replay_request import _OrdinaryDatedSectionRead, _StockSectionRead


SCHEMA = "lawvm.provision_state.v1"
type ProvisionStateSpecVersion = Literal["0.4", "0.5"]
SPEC_VERSION: Literal["0.4"] = "0.4"
DRAFT_SPEC_VERSION: Literal["0.5"] = "0.5"
DUMP_SCHEMA = "lawvm.dump.v1"

type CommittedSourceLocatorProvider = Callable[[LegalAddress, ProvisionVersion], SourceLocator | None]

_FI_PROSE_SECTION_RE = re.compile(r"^\s{0,16}(?P<number>\d{1,6})\s{0,8}(?P<letter>[A-Za-z])?\s{0,8}§\s{0,16}$")
_FI_HYBRID_SECTION_RE = re.compile(
    r"^\s{0,16}section\s{0,8}:\s{0,8}(?P<number>\d{1,6})\s{0,8}(?P<letter>[A-Za-z])?\s{0,8}§\s{0,16}$"
)
_FI_SUFFIX_AS_SUBSECTION_RE = re.compile(
    r"^\s*section\s*:\s*(?P<number>\d+)\s*/\s*subsection\s*:\s*(?P<letter>[A-Za-z])\s*$"
)
_FI_SPACED_SECTION_LABEL_RE = re.compile(r"^(?P<number>\d+)\s+(?P<letter>[A-Za-z])$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QUERY_TYPES = frozenset({"governing", "in_force"})

# Rollback flag (Pro §5). Fixed-term statute bounds are DEFAULT-ON since seam
# spec 0.2 (corpus soak criteria met: residual blocking statutes well under
# 0.1%, all typed, zero ambiguous). Set to "0"/"false" to restore the 0.1
# flag-OFF behavior (no expired/expiry_unverified statuses). Extraction and
# diagnostics are always available; only the selection/seam SEMANTICS are
# gated.
FIXED_TERM_BOUNDS_FLAG = "LAWVM_ENABLE_FIXED_TERM_STATUTE_BOUNDS"

def _fixed_term_bounds_enabled() -> bool:
    return os.environ.get(FIXED_TERM_BOUNDS_FLAG, "1") not in ("0", "false", "False")


# Rollback flag for timeline-integrity surfacing. When a replayed timeline
# carries break evidence (see lawvm.tools.timeline_integrity), the seam marks
# the response instead of serving a clean-looking answer. Default ON; set to
# "0"/"false" to restore the prior (dishonest) behavior. Responses for
# statutes WITHOUT break evidence are byte-identical either way.
TIMELINE_INTEGRITY_FLAG = "LAWVM_ENABLE_TIMELINE_INTEGRITY_SURFACING"


def _timeline_integrity_enabled() -> bool:
    return os.environ.get(TIMELINE_INTEGRITY_FLAG, "1") not in ("0", "false", "False")


@dataclass(frozen=True)
class FixedTermSeamOverlay:
    """Computed fixed-term outcome for one PIT query, applied at the seam.

    The typed disposition is shared with the checked validity account.  UK's
    still-independent extractor maps its two blocking residual forms into the
    same ``unresolved`` disposition; Finland carries the checked account.
    """

    disposition: ValidityDisposition
    diagnostic_code: str
    valid_until: str = ""
    expires_on: str = ""
    bound: StatuteValidityBound | None = None
    late_extension_gap: bool = False
    validity_account: StatuteValidityAccount | None = None


@dataclass(frozen=True)
class AddressResolution:
    """Resolved timeline address, preserving ambiguity as data."""

    resolution_status: str
    requested: str
    address: LegalAddress | None = None
    timeline: ProvisionTimeline | None = None
    candidates: tuple[LegalAddress, ...] = ()
    suggestions: tuple[LegalAddress, ...] = ()
    mode: str = ""
    projection_origin_address: LegalAddress | None = None
    projection_metadata_address: LegalAddress | None = None
    # Bound projection of a whole-statute materialization attempted while
    # resolving (embedded-descendant projection); conserved into the response
    # so a blocking materialization overrides address_not_found.
    materialization_integrity: BoundMaterializationIntegrity | None = None


@dataclass(frozen=True, slots=True)
class _CheckedBaseOverride:
    contribution: "TimelineProducedVersionRow"
    superseded: "TimelineProducedVersionRow"


def main(args: Any) -> None:
    asyncio.run(_main(args))


def emit_finnish_replay_refusal(args: Any, refusal: ValueError) -> bool:
    """Render a known replay refusal on stderr at the command boundary."""
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
        FinlandParentCompositionReceivingRefusal,
    )
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
    )

    if not isinstance(refusal, (
        FinlandParentCompositionReceivingOutcomeRefusal, FinlandParentCompositionReceivingRefusal,
        TransparentDirectSectionFamilyAssemblyRefusal,
    )):
        return False
    command = getattr(args, "command", "provision-state")
    subject = (
        refusal.evaluation.binding.work_id
        if isinstance(refusal, TransparentDirectSectionFamilyAssemblyRefusal)
        else refusal.finland_disagreement.candidate.base.statute_id
    )
    if provision := getattr(args, "provision", None):
        subject += f" {provision}"
    if command != "ops" and (as_of := getattr(args, "as_of", None)):
        subject += f" as of {as_of}"
    if isinstance(refusal, TransparentDirectSectionFamilyAssemblyRefusal):
        evaluation = refusal.evaluation
        print(
            f"lawvm {command}: cannot establish the requested text of "
            f"{subject} ({evaluation.reason_code}).",
            file=sys.stderr,
        )
        parent = refusal.__cause__
        if not isinstance(parent, (
            FinlandParentCompositionReceivingOutcomeRefusal, FinlandParentCompositionReceivingRefusal,
        )):
            return True
    else:
        parent = refusal
    disagreement = parent.finland_disagreement
    if not disagreement.findings:
        return isinstance(refusal, TransparentDirectSectionFamilyAssemblyRefusal)
    primary = disagreement.findings[0]
    if isinstance(refusal, TransparentDirectSectionFamilyAssemblyRefusal):
        print(primary.detail, file=sys.stderr)
    else:
        print(
            f"lawvm {command}: replay refused for {subject} ({primary.code.value}). "
            f"{primary.detail}",
            file=sys.stderr,
        )
    # A finding indexes the candidate that was actually checked.
    terminal_paths = {finding.path.partition(".")[0] for finding in disagreement.findings}
    sources = dict.fromkeys(
        f"{terminal.source_work_id} ({terminal.terminal_kind.value})"
        for index, terminal in enumerate(disagreement.candidate.source_terminals)
        if f"source_terminals[{index}]" in terminal_paths
    )
    if sources:
        print("Sources cited by replay checks: " + ", ".join(sources), file=sys.stderr)
    else:
        print("Source attribution unavailable for this refusal.", file=sys.stderr)
    return True


def _emit_replay_progress(statute_id: str, stream: TextIO | None) -> None:
    if stream is not None:
        print(f"Replaying {statute_id}...", file=stream)


async def _main(args: Any) -> None:
    from lawvm.finland.ordinary_repeal_read import OrdinaryRepealReadRefusal
    from lawvm.provision_state import resolve_provision_state

    try:
        payload = resolve_provision_state(
            statute_id=args.statute_id,
            jurisdiction=args.jurisdiction,
            provision=args.provision,
            as_of=args.as_of,
            query_type=args.query_type,
            territory=args.territory,
            include_ir=args.include_ir,
            status_stream=sys.stderr,
            _ordinary_cli_bound_amendment_policy=True,
        )
    except OrdinaryRepealReadRefusal as refusal:
        print(f"lawvm provision-state: {refusal}", file=sys.stderr)
        raise SystemExit(1) from None
    except ValueError as refusal:
        if not emit_finnish_replay_refusal(args, refusal):
            raise
        raise SystemExit(1) from None
    _emit_cli_diagnostic(payload, stream=sys.stderr)
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))
    if payload.get("provision_status") in {
        "invalid_address",
        "invalid_query",
        "unsupported_jurisdiction",
    }:
        raise SystemExit(2)


def _emit_cli_diagnostic(payload: Mapping[str, Any], *, stream: Any) -> None:
    """Render human-facing diagnostics while preserving the JSON seam payload."""

    status = str(payload.get("provision_status") or "")
    if status == "unsupported_jurisdiction":
        jurisdiction = str(payload.get("jurisdiction") or "")
        print(
            "ERROR: LAWVM_PROVISION_STATE_JURISDICTION_UNSUPPORTED: "
            "lawvm provision-state replays Finland only; "
            f"refusing jurisdiction {jurisdiction!r}.",
            file=stream,
        )
        return

    diagnostic = payload.get("diagnostic")
    if not isinstance(diagnostic, Mapping):
        return

    query = payload.get("query")
    provision = ""
    if isinstance(query, Mapping):
        provision = str(query.get("provision") or "")
    if not provision:
        provision = str(payload.get("section_filter") or "")

    message = str(diagnostic.get("message") or "provision selector could not be resolved")
    target = f" {provision!r}" if provision else ""
    if status == "invalid_address":
        print(f"ERROR: invalid --provision{target}: {message}", file=stream)
    elif status == "invalid_query":
        field = str(diagnostic.get("field") or "query")
        option = f"--{field.replace('_', '-')}"
        print(f"ERROR: invalid {option}: {message}", file=stream)
    elif status == "address_not_found":
        print(f"note: --provision{target} was not found: {message}", file=stream)
    else:
        print(f"note: --provision{target}: {message}", file=stream)

    suggestions = diagnostic.get("suggestions")
    if isinstance(suggestions, list) and suggestions:
        print(f"help: try {str(suggestions[0])!r}", file=stream)

    nearby = diagnostic.get("nearby_address_candidates")
    if isinstance(nearby, list) and nearby:
        candidate_texts = [
            str(item.get("text"))
            for item in nearby
            if isinstance(item, Mapping) and item.get("text")
        ]
        if candidate_texts:
            print(
                "help: nearest materialized addresses include: "
                + ", ".join(candidate_texts[:5]),
                file=stream,
            )


def build_provision_state_response(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...] = (),
    statute_id: str,
    jurisdiction: str,
    provision: str,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    include_ir: bool = False,
    title: str = "",
    base: IRStatute | None = None,
    timeline_breaks: tuple[TimelineBreak, ...] = (),
    temporal_schedule_deltas: tuple[TemporalScheduleDelta, ...] = (),
    findings: tuple[Finding, ...] = (),
    source_xml_provider: Callable[[str], bytes | None] | None = None,
    committed_source_locator_provider: CommittedSourceLocatorProvider | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION,
    _checked_base_overrides: tuple[_CheckedBaseOverride, ...] = (),
) -> dict[str, Any]:
    """Project the dated result from the supplied timelines."""
    return _build_provision_state_response(
        timelines=timelines,
        migration_events=migration_events,
        statute_id=statute_id,
        jurisdiction=jurisdiction,
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        include_ir=include_ir,
        title=title,
        base=base,
        timeline_breaks=timeline_breaks,
        temporal_schedule_deltas=temporal_schedule_deltas,
        findings=findings,
        source_xml_provider=source_xml_provider,
        committed_source_locator_provider=committed_source_locator_provider,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
        spec_version=spec_version,
        _checked_base_overrides=_checked_base_overrides,
    )


def _build_provision_state_response(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    migration_events: tuple[MigrationEvent, ...] = (),
    statute_id: str,
    jurisdiction: str,
    provision: str,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    include_ir: bool = False,
    title: str = "",
    base: IRStatute | None = None,
    timeline_breaks: tuple[TimelineBreak, ...] = (),
    temporal_schedule_deltas: tuple[TemporalScheduleDelta, ...] = (),
    findings: tuple[Finding, ...] = (),
    source_xml_provider: Callable[[str], bytes | None] | None = None,
    committed_source_locator_provider: CommittedSourceLocatorProvider | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
    checked_original_fixed_term_expiry: "FixedTermExtraction | None" = None,
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION,
    _checked_base_overrides: tuple[_CheckedBaseOverride, ...] = (),
) -> dict[str, Any]:
    """Return a stable provision-state response for one PIT address query."""

    include_identity = spec_version == DRAFT_SPEC_VERSION
    query_diagnostic = provision_query_diagnostic(as_of=as_of, query_type=query_type)
    if query_diagnostic is not None:
        return invalid_query_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            diagnostic=query_diagnostic,
            spec_version=spec_version,
        )
    selector_diagnostic = provision_selector_diagnostic(
        jurisdiction=jurisdiction,
        provision=provision,
    )
    if selector_diagnostic is not None:
        return invalid_provision_selector_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            diagnostic=selector_diagnostic,
            spec_version=spec_version,
        )

    query = _query_payload(
        statute_id=statute_id,
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    query_type_literal = _query_type_literal(query_type)
    resolution = resolve_address_for_query(
        timelines,
        provision,
        as_of=as_of,
        query_type=query_type_literal,
        territory=territory,
        base=base,
        statute_id=statute_id,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    if resolution.resolution_status == "resolved":
        # Route guards run first. This choke point covers a resolved subject
        # whose route did not already bind a blocking account.
        existing_integrity = resolution.materialization_integrity
        if existing_integrity is None or not existing_integrity.account.is_degraded:
            resolution = _guard_resolved_public_selection(
                resolution,
                timelines=timelines,
                as_of=as_of,
                query_type=query_type_literal,
                territory=territory,
                base=base,
                statute_id=statute_id,
                admission_context=admission_context,
                required_effect_influence_account=required_effect_influence_account,
            )
    if not _timeline_integrity_enabled():
        timeline_breaks = ()
    relevant_breaks = _relevant_timeline_breaks(
        timeline_breaks,
        address=resolution.address,
        candidates=resolution.candidates,
        requested=provision,
        as_of=as_of,
        include_identity=include_identity,
    )
    if resolution.resolution_status != "resolved":
        selection_breaks = _legacy_base_override_breaks(
            _checked_base_overrides, timelines, resolution, None,
            statute_id=statute_id, as_of=as_of, query_type=query_type_literal, territory=territory,
            checked_original_fixed_term_expiry=checked_original_fixed_term_expiry,
        )
        if selection_breaks:
            relevant_breaks = sorted_breaks(
                (*relevant_breaks, *selection_breaks), include_identity=include_identity,
            )
        return _unresolved_response(
            resolution=resolution, migration_events=migration_events, relevant_breaks=relevant_breaks,
            statute_id=statute_id, jurisdiction=jurisdiction, query=query, as_of=as_of, query_type=query_type,
            territory=territory, title=title, spec_version=spec_version, selection_unverified=bool(selection_breaks),
        )

    if resolution.timeline is None:
        raise AssertionError("invariant violated: resolution.timeline is not None")
    selection = select_active_version_ex(
        resolution.timeline,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    selection = _mask_descendant_selection_by_ancestor_tombstone(
        timelines=timelines,
        address=resolution.address,
        selection=selection,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    overlay = (
        None
        if any(break_governs_as_of(item, as_of) for item in relevant_breaks)
        else _fixed_term_overlay(
            timelines=timelines,
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            selection=selection,
            as_of=as_of,
            query_type=query_type,
            checked_original_fixed_term_expiry=checked_original_fixed_term_expiry,
        )
    )
    if overlay is None:
        selection_breaks = _legacy_base_override_breaks(
            _checked_base_overrides, timelines, resolution, selection,
            statute_id=statute_id, as_of=as_of, query_type=query_type_literal, territory=territory,
            checked_original_fixed_term_expiry=checked_original_fixed_term_expiry,
        )
        if selection_breaks:
            relevant_breaks = sorted_breaks(
                (*relevant_breaks, *selection_breaks), include_identity=include_identity,
            )
    tl_marker, tl_block, tl_blocking = _timeline_integrity_payloads(
        relevant_breaks, as_of, include_identity=include_identity,
    )
    return _selected_response(
        timelines=timelines,
        selection=selection,
        resolution=resolution,
        migration_events=migration_events,
        statute_id=statute_id,
        jurisdiction=jurisdiction,
        query=query,
        include_ir=include_ir,
        title=title,
        base=base,
        overlay=overlay,
        timeline_broken_at=tl_marker,
        timeline_integrity=tl_block,
        timeline_blocking=tl_blocking,
        temporal_schedule_deltas=temporal_schedule_deltas,
        findings=findings,
        source_xml_provider=source_xml_provider,
        committed_source_locator_provider=committed_source_locator_provider,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
        spec_version=spec_version,
    )


def _unresolved_response(
    *,
    resolution: AddressResolution,
    migration_events: tuple[MigrationEvent, ...],
    relevant_breaks: tuple[TimelineBreak, ...],
    statute_id: str,
    jurisdiction: str,
    query: dict[str, Any],
    as_of: str,
    query_type: str,
    territory: str | None,
    title: str,
    spec_version: ProvisionStateSpecVersion,
    selection_unverified: bool = False,
) -> dict[str, Any]:
    """Assemble the unresolved envelope from already resolved evidence."""
    include_identity = spec_version == DRAFT_SPEC_VERSION
    tl_marker, tl_block, tl_blocking = _timeline_integrity_payloads(
        relevant_breaks, as_of, include_identity=include_identity,
    )
    mat_integrity = resolution.materialization_integrity
    mat_wire: dict[str, Any] | None = None
    if mat_integrity is not None:
        # The admitted wire is the same value for both the hash and emission.
        mat_wire = _verify_materialization_projection(
            mat_integrity.account,
            mat_integrity.projection,
            statute_id=statute_id,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            wire_json=mat_integrity.wire_json,
        )
    mat_blocking = mat_integrity is not None and mat_integrity.account.is_degraded
    if mat_blocking:
        # A degraded materialization could own the very node the query names.
        # Materialization controls the status; keep any break evidence too.
        status = "materialization_unverified"
    elif tl_blocking:
        status = "timeline_unverified"
    else:
        status = resolution.resolution_status
    if tl_block is not None and resolution.resolution_status != "materialization_unverified":
        # Keep an observed resolution outcome even when a break precludes relying on it.
        tl_block = {**tl_block, "resolution_status": resolution.resolution_status}
    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "spec_version": spec_version,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "title": title,
        "provision_status": status,
        "query": query,
        "resolved_address": None,
        "lineage": _lineage_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            address=None,
            migration_events=migration_events,
            as_of=as_of,
        ),
        "address_candidates": [
            _address_wire(candidate, include_identity=include_identity) for candidate in resolution.candidates
        ],
        "selection": None,
        "hashes": _hash_payload(
            payload_status=status,
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            query=query,
            address=None,
            lineage=None,
            version=None,
            content_hash="",
            timeline_broken_at=tl_marker,
            timeline_integrity=tl_block,
            materialization_integrity=mat_wire,
        ),
        "engine": _engine_payload(),
        "source_locator": None,
        "source_locator_status": "unavailable_unresolved_provision",
    }
    diagnostic = None if selection_unverified else _address_resolution_diagnostic(resolution)
    if diagnostic is not None:
        payload["diagnostic"] = diagnostic
    if tl_block is not None:
        payload["timeline_broken_at"] = tl_marker
        payload["timeline_integrity"] = tl_block
    if mat_integrity is not None:
        payload["materialization_integrity"] = mat_wire
    if mat_blocking or selection_unverified:
        payload["version"] = None
        payload["text"] = {"rendered": "", "available": False}
    return payload


def _mask_descendant_selection_by_ancestor_tombstone(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    address: LegalAddress | None,
    selection: VersionSelectionResult,
    as_of: str,
    query_type: str,
    territory: str | None,
) -> VersionSelectionResult:
    """Make direct provision reads respect selected ancestor tombstones.

    PIT materialization already suppresses descendants under a selected
    whole-node repeal tombstone. A single-address provision-state query must
    expose the same legal state; otherwise a repealed chapter can disappear from
    the materialized statute while its child sections remain directly readable.
    """

    if address is None or selection.selection_status != "selected" or selection.version is None:
        return selection
    child_version = selection.version
    for depth in range(len(address.path) - 1, 0, -1):
        ancestor_address = LegalAddress(path=address.path[:depth])
        ancestor_timeline = timelines.get(ancestor_address)
        if ancestor_timeline is None:
            continue
        ancestor_selection = select_active_version_ex(
            ancestor_timeline,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )
        ancestor_version = ancestor_selection.version
        if ancestor_version is None:
            continue
        if (
            ancestor_version.content is not None
            and not content_is_repeal_placeholder(ancestor_version.content)
        ):
            continue
        if (ancestor_version.effective, ancestor_version.enacted) < (
            child_version.effective,
            child_version.enacted,
        ):
            continue
        ancestor_certificate = ancestor_selection.certificate
        return VersionSelectionResult(
            selection_status="selected",
            version=replace(ancestor_version, content=None, content_hash=""),
            certificate=VersionSelectionCoverage(
                address=address,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                selected_rail=(
                    ancestor_certificate.selected_rail
                    if ancestor_certificate is not None
                    and ancestor_certificate.selected_rail in {"overlay", "background"}
                    else "background"
                ),
                candidate_count=(
                    ancestor_certificate.candidate_count
                    if ancestor_certificate is not None
                    else 0
                ),
                selected_effective=ancestor_version.effective,
                selected_enacted=ancestor_version.enacted,
            ),
        )
    return selection


def provision_selector_diagnostic(
    *,
    jurisdiction: str,
    provision: str,
) -> dict[str, Any] | None:
    """Return an early diagnostic for definitely malformed provision selectors."""

    if jurisdiction != "fi":
        return None
    raw_text = str(provision or "")
    text = raw_text.strip()
    if not text:
        return {
            "code": "FI_PROVISION_SELECTOR_EMPTY",
            "message": "empty --provision is not a valid LawVM legal address",
            "suggestions": [],
        }
    if raw_text != text:
        canonical = _canonical_address_selector(text)
        return {
            "code": "LAWVM_PROVISION_SELECTOR_NON_CANONICAL_WHITESPACE",
            "message": "LawVM legal-address selectors must not contain leading or trailing whitespace",
            "suggestions": [canonical] if canonical is not None else [],
        }
    hybrid = _FI_HYBRID_SECTION_RE.fullmatch(text)
    if hybrid is not None:
        suggestion = _fi_section_suggestion(hybrid.group("number"), hybrid.group("letter"))
        return {
            "code": "FI_PROVISION_SELECTOR_MALFORMED_HYBRID",
            "message": (
                "LawVM legal-address selectors are kind:label paths without the Finnish § sign"
            ),
            "suggestions": [suggestion],
        }
    prose = _FI_PROSE_SECTION_RE.fullmatch(text)
    if prose is not None:
        suggestion = _fi_section_suggestion(prose.group("number"), prose.group("letter"))
        return {
            "code": "FI_PROVISION_SELECTOR_UNSUPPORTED_PROSE_NOTATION",
            "message": (
                "this looks like Finnish pykälä notation; LawVM CLI selectors expect "
                "a canonical LawVM address"
            ),
            "suggestions": [suggestion],
        }
    suffix_as_subsection = _FI_SUFFIX_AS_SUBSECTION_RE.fullmatch(text)
    if suffix_as_subsection is not None:
        suggestion = _fi_section_suggestion(
            suffix_as_subsection.group("number"),
            suffix_as_subsection.group("letter"),
        )
        return {
            "code": "FI_PROVISION_SELECTOR_SUFFIX_AS_SUBSECTION",
            "message": (
                "Finnish letter suffixes such as '127 a §' are section labels, "
                "not subsection labels"
            ),
            "suggestions": [suggestion],
        }
    malformed_parts = [part.strip() for part in text.split("/") if ":" not in part]
    if malformed_parts:
        return {
            "code": "LAWVM_PROVISION_SELECTOR_MALFORMED_PATH",
            "message": "LawVM legal-address path segments must be kind:label pairs",
            "suggestions": [],
            "malformed_segments": malformed_parts,
        }
    for part in text.split("/"):
        kind, label = (piece.strip() for piece in part.split(":", 1))
        spaced_section = _FI_SPACED_SECTION_LABEL_RE.fullmatch(label)
        if kind == "section" and spaced_section is not None:
            suggestion = _fi_section_suggestion(
                spaced_section.group("number"),
                spaced_section.group("letter"),
            )
            return {
                "code": "FI_PROVISION_SELECTOR_NON_CANONICAL_SECTION_LABEL",
                "message": (
                    "Finnish letter-suffixed section labels must use compact "
                    "canonical LawVM form"
                ),
                "suggestions": [suggestion],
            }
    canonical = _canonical_address_selector(text)
    if canonical is not None and canonical != text:
        return {
            "code": "LAWVM_PROVISION_SELECTOR_NON_CANONICAL_WHITESPACE",
            "message": "LawVM legal-address selectors must not contain whitespace around path separators, kinds, or labels",
            "suggestions": [canonical],
        }
    return None


def _canonical_address_selector(value: str) -> str | None:
    parts: list[str] = []
    for part in value.split("/"):
        if ":" not in part:
            return None
        kind, label = part.split(":", 1)
        kind = kind.strip()
        label = label.strip()
        if not kind or not label:
            return None
        parts.append(f"{kind}:{label}")
    return "/".join(parts)


def provision_query_diagnostic(
    *,
    as_of: str,
    query_type: str,
) -> dict[str, Any] | None:
    """Return an early diagnostic for definitely malformed PIT query fields."""

    if query_type not in _QUERY_TYPES:
        return {
            "code": "LAWVM_PROVISION_QUERY_TYPE_INVALID",
            "field": "query_type",
            "message": "query_type must be one of: governing, in_force",
            "allowed_values": sorted(_QUERY_TYPES),
        }
    text = str(as_of or "")
    if not text:
        return {
            "code": "LAWVM_PROVISION_AS_OF_EMPTY",
            "field": "as_of",
            "message": "as_of must be a non-empty ISO date in YYYY-MM-DD form",
            "expected_format": "YYYY-MM-DD",
        }
    if _ISO_DATE_RE.fullmatch(text) is None:
        return {
            "code": "LAWVM_PROVISION_AS_OF_INVALID",
            "field": "as_of",
            "message": "as_of must be exactly an ISO date in YYYY-MM-DD form",
            "expected_format": "YYYY-MM-DD",
            "received": as_of,
        }
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        return {
            "code": "LAWVM_PROVISION_AS_OF_INVALID",
            "field": "as_of",
            "message": "as_of must be a real calendar date in YYYY-MM-DD form",
            "expected_format": "YYYY-MM-DD",
            "received": as_of,
        }
    return None


def invalid_provision_selector_payload(
    *,
    jurisdiction: str,
    statute_id: str,
    provision: str,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    diagnostic: Mapping[str, Any],
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION,
) -> dict[str, Any]:
    """Return a stable invalid-address seam payload without running replay."""

    query = _query_payload(
        statute_id=statute_id,
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    return {
        "schema": SCHEMA,
        "spec_version": spec_version,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "title": "",
        "provision_status": "invalid_address",
        "query": query,
        "resolved_address": None,
        "lineage": _lineage_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            address=None,
            migration_events=(),
            as_of=as_of,
        ),
        "address_candidates": [],
        "selection": None,
        "hashes": _hash_payload(
            payload_status="invalid_address",
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            query=query,
            address=None,
            lineage=None,
            version=None,
            content_hash="",
        ),
        "engine": _engine_payload(),
        "source_locator": None,
        "source_locator_status": "unavailable_invalid_provision",
        "diagnostic": dict(diagnostic),
    }


def invalid_query_payload(
    *,
    jurisdiction: str,
    statute_id: str,
    provision: str,
    as_of: str,
    query_type: str = "governing",
    territory: str | None = None,
    diagnostic: Mapping[str, Any],
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION,
) -> dict[str, Any]:
    """Return a stable invalid-query seam payload without running replay."""

    query = _query_payload(
        statute_id=statute_id,
        provision=provision,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    return {
        "schema": SCHEMA,
        "spec_version": spec_version,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "title": "",
        "provision_status": "invalid_query",
        "query": query,
        "resolved_address": None,
        "lineage": _lineage_payload(
            jurisdiction=jurisdiction,
            statute_id=statute_id,
            address=None,
            migration_events=(),
            as_of=as_of,
        ),
        "address_candidates": [],
        "selection": None,
        "hashes": _hash_payload(
            payload_status="invalid_query",
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            query=query,
            address=None,
            lineage=None,
            version=None,
            content_hash="",
        ),
        "engine": _engine_payload(),
        "source_locator": None,
        "source_locator_status": "unavailable_invalid_query",
        "diagnostic": dict(diagnostic),
    }


def _relevant_timeline_breaks(
    timeline_breaks: tuple[TimelineBreak, ...],
    *,
    address: LegalAddress | None,
    candidates: tuple[LegalAddress, ...],
    requested: str,
    as_of: str,
    include_identity: bool,
) -> tuple[TimelineBreak, ...]:
    """Statute-scoped breaks always apply; address-scoped only on target match."""
    if not timeline_breaks:
        return ()
    if address is not None:
        candidates = (address,)
    unresolved_suffix = not candidates
    if unresolved_suffix:
        requested_address = _parse_addr(requested)
        if requested_address is not None:
            candidates = (requested_address,)
    relevant = []
    for item in timeline_breaks:
        if item.scope == "statute":
            relevant.append(item)
        elif (item.scope != "window" or break_governs_as_of(item, as_of)) and any(
            break_matches_address(item, candidate, unresolved_suffix=unresolved_suffix)
            for candidate in candidates
        ):
            relevant.append(item)
    return sorted_breaks(relevant, include_identity=include_identity)


def _checked_snapshot_node(version: ProvisionVersion, root: LegalAddress, target: LegalAddress) -> IRNode | None:
    if target == root or version.content is None:
        return version.content
    return next((
        node for address, node in iter_flattened_addressed_descendants(version.content, root)
        if address == target
    ), None)


def _legacy_base_override_breaks(
    overrides: tuple[_CheckedBaseOverride, ...],
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    resolution: AddressResolution,
    selection: VersionSelectionResult | None,
    *,
    statute_id: str,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: str | None,
    checked_original_fixed_term_expiry: "FixedTermExtraction | None" = None,
) -> tuple[TimelineBreak, ...]:
    """Withhold only the requested value or absence that the checked pair contradicts."""
    if not overrides or resolution.resolution_status not in {"resolved", "address_not_found"}:
        return ()
    requested = resolution.address or _parse_addr(resolution.requested)
    if requested is None:
        return ()
    selected = selection.version if selection is not None else None
    breaks = []
    for override in overrides:
        root = override.superseded.address
        if not requested.has_prefix(root):
            continue
        superseded = override.superseded.final_version
        contribution = override.contribution.final_version
        if not eligible(contribution, as_of, query_type):
            continue
        after = _checked_snapshot_node(contribution, root, requested)
        before = _checked_snapshot_node(superseded, root, requested)
        if before == after or (selected.content if selected is not None else None) == after:
            continue
        if selected is not None and selected.effective > contribution.effective:
            continue

        timeline = timelines.get(root)
        if timeline is None or contribution not in timeline.versions:
            continue
        root_selection = selection if requested == root else select_active_version_ex(
            timeline, as_of=as_of, query_type=query_type, territory=territory,
        )
        if root_selection is None or root_selection.version != superseded:
            continue
        if selection is None and _fixed_term_overlay(
            timelines=timelines, statute_id=statute_id, jurisdiction="fi",
            selection=root_selection, as_of=as_of, query_type=query_type,
            checked_original_fixed_term_expiry=checked_original_fixed_term_expiry,
        ) is not None:
            continue
        breaks.append(TimelineBreak(
            amendment_id=version_source_grouping_key(contribution),
            diagnostic_code="selection.checked_same_instant_override_unverified",
            scope="address",
            target_address=requested,
            target_unit_kind=requested.path[-1][0],
            target_section=next((label for kind, label in reversed(requested.path) if kind == "section"), ""),
            effective=contribution.effective,
            reason="The amendment replaces the original wording at commencement, but this reader cannot verify the requested text.",
        ))
    return tuple(breaks)


def _timeline_integrity_payloads(
    relevant_breaks: tuple[TimelineBreak, ...],
    as_of: str,
    *,
    include_identity: bool,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, bool]:
    """Build (timeline_broken_at marker, timeline_integrity block, blocking)."""
    if not relevant_breaks:
        return None, None, False
    governing = tuple(
        item for item in relevant_breaks if break_governs_as_of(item, as_of)
    )
    blocking = bool(governing)
    anchor = governing[0] if governing else relevant_breaks[0]
    marker = {
        "amendment_id": anchor.amendment_id,
        "diagnostic_code": anchor.diagnostic_code,
    }
    block: dict[str, Any] = {
        "timeline_status": "timeline_broken",
        "blocking": blocking,
        "broken_at": anchor.to_wire(include_identity=include_identity),
        "breaks": [item.to_wire(include_identity=include_identity) for item in relevant_breaks],
    }
    return marker, block, blocking


def _relevant_temporal_schedule_deltas(
    deltas: tuple[TemporalScheduleDelta, ...],
    *,
    address: LegalAddress,
    as_of: str,
    version: ProvisionVersion | None,
) -> tuple[TemporalScheduleDelta, ...]:
    if (
        not deltas or version is None or version.source is None or version.content is None
        or type(version.replay_origin) is not ProvisionWriteOrigin
    ):
        return ()
    origin = version.replay_origin
    content_hash = irnode_content_hash(version.content)
    relevant = []
    for delta in deltas:
        interval = delta.interval
        if (
            interval.target_address == address == origin.landed_target
            and interval.op_id == origin.op_id
            and interval.fold_sequence == version.operation_sequence
            and interval.source_work_id == version.source.statute_id
            and interval.effective == version.effective <= as_of < interval.expires == version.expires
            and interval.enacted == version.enacted
            and interval.variant_kind == version.variant_kind
            and interval.payload_hash == content_hash
        ):
            relevant.append(delta)
    return tuple(relevant)


def _temporal_schedule_payload(
    deltas: tuple[TemporalScheduleDelta, ...],
    *,
    include_identity: bool,
) -> dict[str, Any] | None:
    if not deltas:
        return None
    return {
        "materialization_status": "materialized",
        "scheduler": "temporal_write_interval_stage_1",
        "hash_role": "excluded_from_derived_state_hash",
        "deltas": [delta.to_wire(include_identity=include_identity) for delta in deltas],
    }


def _fixed_term_overlay(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    statute_id: str,
    jurisdiction: str,
    selection: VersionSelectionResult,
    as_of: str,
    query_type: str,
    checked_original_fixed_term_expiry: "FixedTermExtraction | None" = None,
) -> FixedTermSeamOverlay | None:
    """Compute the statute-level fixed-term outcome for this query, or None.

    Priority rule (Pro §7): ordinary timeline selection runs FIRST; the
    statute-validity overlay applies ONLY when a LIVE version would otherwise be
    selected. Repeal/tombstone/absent therefore beats expiry — a non-live
    selection is left untouched.
    """
    if not _fixed_term_bounds_enabled():
        return None
    version = selection.version
    if version is None or version.content is None:
        # absent / tombstone / repealed — ordinary selection wins.
        return None

    if jurisdiction == "uk":
        from lawvm.core.statute_validity import governing_bound, late_extension_gap
        from lawvm.uk_legislation.fixed_term_expiry import (
            UK_FIXED_TERM_EXPIRY_AMBIGUOUS as fixed_term_expiry_ambiguous,
            extract_fixed_term_bounds as extract_uk_fixed_term_bounds,
            governing_unparseable as uk_governing_unparseable,
            has_ambiguity as uk_has_ambiguity,
        )

        extraction = extract_uk_fixed_term_bounds(
            statute_id=statute_id, timelines=timelines
        )
        extraction_has_candidate = extraction.has_candidate
        extraction_is_ambiguous = uk_has_ambiguity(extraction)
        unresolved = uk_governing_unparseable(
            extraction, as_of=as_of, query_type=query_type
        )
        extraction_bounds = extraction.bounds
        if not extraction_has_candidate:
            return None
        if extraction_is_ambiguous:
            return FixedTermSeamOverlay(
                disposition=ValidityDisposition.UNRESOLVED,
                diagnostic_code=fixed_term_expiry_ambiguous,
            )
        if unresolved is not None:
            return FixedTermSeamOverlay(
                disposition=ValidityDisposition.UNRESOLVED,
                diagnostic_code=unresolved.code,
            )
        bound = governing_bound(
            extraction_bounds, as_of=as_of, query_type=query_type
        )
        if bound is None or not is_expired_at(bound, as_of):
            return None
        return FixedTermSeamOverlay(
            disposition=ValidityDisposition.EXPIRED,
            diagnostic_code="",
            valid_until=bound.valid_until,
            expires_on=bound.expires_on,
            bound=bound,
            late_extension_gap=late_extension_gap(extraction_bounds, bound),
        )

    from lawvm.finland.fixed_term_expiry import (
        FIXED_TERM_EXPIRY_AMBIGUOUS,
        build_validity_account,
        combine_fixed_term_extractions,
        extract_fixed_term_bounds,
    )

    extraction = combine_fixed_term_extractions(
        extract_fixed_term_bounds(statute_id=statute_id, timelines=timelines),
        checked_original_fixed_term_expiry,
    )
    account = build_validity_account(
        extraction,
        as_of=as_of,
        query_type=query_type,
        subject_state=ValiditySubjectState.LIVE,
    )
    check = check_statute_validity_account(account)
    if not check.valid():
        return FixedTermSeamOverlay(
            disposition=ValidityDisposition.UNRESOLVED,
            diagnostic_code=VALIDITY_ACCOUNT_INVALID,
            validity_account=account,
        )
    if account.disposition in {
        ValidityDisposition.NOT_YET_EFFECTIVE,
        ValidityDisposition.ACTIVE,
        ValidityDisposition.NOT_COMPUTED,
    }:
        return None
    if account.disposition is ValidityDisposition.UNRESOLVED:
        diagnostic_code = account.diagnostic_code
        if diagnostic_code == VALIDITY_ACCOUNT_CONFLICT:
            # The core account owns the conflict fact; only the FI producer
            # owns the jurisdiction-local diagnostic namespace.
            diagnostic_code = FIXED_TERM_EXPIRY_AMBIGUOUS
        return FixedTermSeamOverlay(
            disposition=account.disposition,
            diagnostic_code=diagnostic_code,
            validity_account=account,
        )
    if account.disposition is not ValidityDisposition.EXPIRED:
        return None
    bound = account.governing_bound
    if bound is None:
        return FixedTermSeamOverlay(
            disposition=ValidityDisposition.UNRESOLVED,
            diagnostic_code=VALIDITY_ACCOUNT_INVALID,
            validity_account=account,
        )
    return FixedTermSeamOverlay(
        disposition=account.disposition,
        diagnostic_code="",
        valid_until=bound.valid_until,
        expires_on=bound.expires_on,
        bound=bound,
        late_extension_gap=account.late_extension_gap,
        validity_account=account,
    )


def _dump_influence_query_type(query_type: str) -> Literal["governing", "in_force"]:
    if query_type == "governing":
        return "governing"
    if query_type == "in_force":
        return "in_force"
    raise ValueError(
        "statute dump influence classification requires query_type "
        f"'governing' or 'in_force', got {query_type!r}"
    )


def build_statute_dump_response(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    statute_id: str,
    jurisdiction: str,
    as_of: str,
    title: str = "",
    query_type: str = "governing",
    territory: str | None = None,
    address_filter: str | None = None,
    flags: Mapping[str, Any] | None = None,
    base: IRStatute | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
    enforce_required_effect_influence: bool = True,
) -> dict[str, Any]:
    """Return a full-statute text-state read with per-section content hashes.

    One JSON document over the governing version of every addressable provision
    at ``as_of``. Per-section ``content_hash`` follows the provision-state seam
    convention (sha256 of the text-only flattening; empty for absent/tombstone).
    Source attribution is read off ``ProvisionVersion.source`` (the amending act),
    never re-derived from johtolause text. Engine identity is excluded from any
    hash, matching the seam discipline.

    A compile-produced required-effect influence that is active for a section
    at this instant is omitted from ``sections`` and recorded under ``refusals``
    with the same nonpositive disposition as the provision response. The
    ``refusals`` member is absent when nothing is withheld.
    ``enforce_required_effect_influence=False`` keeps the predecessor route:
    the selected text stays visible.
    """

    selected: list[dict[str, Any]] = []
    refusals: list[dict[str, Any]] = []
    filter_addr = _parse_addr(address_filter) if address_filter else None
    filter_suffix = filter_addr.path if filter_addr is not None else None
    influence_query = (
        _dump_influence_query_type(query_type)
        if required_effect_influence_account is not None
        and enforce_required_effect_influence
        else None
    )
    for address in sorted(timelines, key=str):
        if filter_suffix is not None and address.path[-len(filter_suffix):] != filter_suffix:
            continue
        timeline = timelines[address]
        selection = select_active_version_ex(
            timeline,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )
        version = selection.version
        if version is None:
            continue
        if version.content is None or content_is_repeal_placeholder(version.content):
            # Tombstoned at as_of: the provision is not part of the text-state read.
            continue
        if influence_query is not None:
            disposition = dump_subject_influence_disposition(
                timelines=timelines,
                address=address,
                as_of=as_of,
                query_type=influence_query,
                territory=territory,
                base=base,
                statute_id=statute_id,
                admission_context=admission_context,
                required_effect_influence_account=required_effect_influence_account,
            )
            if disposition is not None:
                refusals.append(disposition)
                continue
        selected.append(
            _dump_section_payload(
                address=address,
                version=version,
            )
        )

    payload: dict[str, Any] = {
        "schema": DUMP_SCHEMA,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "title": title,
        "as_of": as_of,
        "query": {
            "query_type": query_type,
            "territory": territory,
            "address_filter": address_filter,
        },
        "flags": dict(flags or {}),
        "section_count": len(selected),
        "sections": selected,
        "engine": _engine_payload(),
    }
    if refusals:
        payload["refusals"] = refusals
    return payload


def _dump_section_payload(
    *,
    address: LegalAddress,
    version: ProvisionVersion,
) -> dict[str, Any]:
    content = version.content
    heading = _heading_text(content) if content is not None else None
    label = content.label if content is not None and content.label else address.leaf_label()
    return {
        "address": _address_wire(address),
        "label": label,
        "heading": heading,
        "text": irnode_to_text(content) if content is not None else "",
        "content_hash": _content_hash(version),
        "version": _version_payload(version),
        "source": _source_payload(version),
    }


def _heading_text(node: IRNode) -> str | None:
    for child in node.children:
        if child.kind is IRNodeKind.HEADING:
            text = irnode_to_text(child).strip()
            return text or None
    return None


def _public_influence_subject_paths(
    resolution: AddressResolution,
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Original requested path, then the bound address when it differs.

    Neither path is widened to the whole work. An unparsed request with no
    bound path cannot be classified and is refused by the caller.
    """

    subjects: list[tuple[tuple[str, str], ...]] = []
    requested = _parse_addr(resolution.requested)
    if (
        requested is not None
        and requested.path
        and requested.root is None
        and requested.special is None
    ):
        subjects.append(requested.path)
    bound = resolution.address
    if (
        bound is not None
        and bound.path
        and bound.root is None
        and bound.special is None
        and bound.path not in subjects
    ):
        subjects.append(bound.path)
    return tuple(subjects)


def _public_selection_influence_integrity(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    resolution: AddressResolution,
    as_of: str | None,
    query_type: Literal["governing", "in_force"] | None,
    territory: Any,
    base: IRStatute | None,
    statute_id: str | None,
    admission_context: TimelineAbsenceAdmissionContext | None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None,
) -> BoundMaterializationIntegrity | None:
    """Bind a blocking PIT account when this subject overlaps active influence.

    Empty and inactive accounts return None. The caller keeps the selection.
    Active overlap consumes ``materialize_pit_ex`` for this same selector;
    whole-work activation is a superset of a path query, so that result is
    degraded and the existing withholding contract can carry it.
    """

    account = required_effect_influence_account
    if account is None:
        return None
    if type(account) is not TimelineRequiredEffectInfluenceAccount:
        raise TypeError(
            "required_effect_influence_account must be an exact "
            "TimelineRequiredEffectInfluenceAccount"
        )
    if account.influence_count == 0:
        return None
    if as_of is None or query_type is None or statute_id is None:
        raise ValueError(
            "public influence classification requires the original query selector"
        )
    affected_work_id = base.statute_id if base is not None else statute_id
    if account.affected_work_id != affected_work_id:
        raise ValueError(
            "influence account and materialization base name different affected works"
        )
    subjects = _public_influence_subject_paths(resolution)
    if not subjects:
        raise ValueError(
            "public influence classification requires the original query path "
            "or the bound subject"
        )
    influence_query_type = (
        TimelineInfluenceQueryType.GOVERNING
        if query_type == "governing"
        else TimelineInfluenceQueryType.IN_FORCE
    )
    active = False
    for requested_path in subjects:
        classification = classify_timeline_required_effect_influence_account(
            account=account,
            query=TimelineInfluenceQuery(
                affected_work_id=affected_work_id,
                instant=as_of,
                query_type=influence_query_type,
                requested_path=requested_path,
            ),
        )
        if classification.activation is TimelineInfluenceActivation.ACTIVE:
            active = True
            break
    if not active:
        return None
    materialized = materialize_pit_ex(
        dict(timelines),
        as_of=as_of,
        base=base,
        query_type=query_type,
        territory=str(territory) if territory is not None else None,
        admission_context=admission_context,
        required_effect_influence_account=account,
    )
    bound = _bound_materialization_integrity(
        materialized,
        statute_id=statute_id,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        value_disposition="no_value",
    )
    if not bound.account.is_degraded:
        raise ValueError(
            "query-local required-effect influence is active but the "
            "consumed materialization did not degrade"
        )
    return bound


def _guard_resolved_public_selection(
    resolution: AddressResolution,
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    as_of: str | None,
    query_type: Literal["governing", "in_force"] | None,
    territory: Any,
    base: IRStatute | None,
    statute_id: str | None,
    admission_context: TimelineAbsenceAdmissionContext | None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None,
) -> AddressResolution:
    """Classify scope and time before a resolved exact, descendant, or suffix read."""

    if resolution.resolution_status != "resolved" or resolution.address is None:
        return resolution
    integrity = _public_selection_influence_integrity(
        timelines=timelines,
        resolution=resolution,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        base=base,
        statute_id=statute_id,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    if integrity is None:
        return resolution
    return replace(resolution, materialization_integrity=integrity)


_DUMP_INFLUENCE_STATUS = "materialization_unverified"
_DUMP_INFLUENCE_RULE = "timeline.required_effect_influence_active"


def dump_subject_influence_disposition(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    address: LegalAddress,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: str | None,
    base: IRStatute | None,
    statute_id: str,
    admission_context: TimelineAbsenceAdmissionContext | None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None,
    enforce: bool = True,
) -> dict[str, Any] | None:
    """Return the shared nonpositive for one address, or None when it may be served.

    Uses the provision-response influence guard. ``enforce=False`` is the
    predecessor route: the caller may still emit the selected text.
    """

    if not enforce or required_effect_influence_account is None:
        return None
    # A facet timeline has no body path. Classify a non-intersecting probe so
    # an exact section scope does not withhold it, while an unknown whole-work
    # scope still does. The wire address stays the facet.
    subject = address
    if not address.path or address.root is not None or address.special is not None:
        subject = LegalAddress(path=(("section", ""),))
    resolution = AddressResolution(
        resolution_status="resolved",
        requested=str(subject),
        address=subject,
        timeline=timelines.get(subject),
        mode="exact",
    )
    integrity = _public_selection_influence_integrity(
        timelines=timelines,
        resolution=resolution,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        base=base,
        statute_id=statute_id,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    if integrity is None:
        return None
    rule_ids = tuple(cause.rule_id for cause in integrity.projection.blocking_causes)
    if _DUMP_INFLUENCE_RULE in rule_ids:
        rule_id = _DUMP_INFLUENCE_RULE
    elif rule_ids:
        rule_id = rule_ids[0]
    else:
        rule_id = _DUMP_INFLUENCE_RULE
    return {
        "address": _address_wire(address),
        "provision_status": _DUMP_INFLUENCE_STATUS,
        "rule_id": rule_id,
        "version": None,
        "text": {"rendered": "", "available": False},
    }


def _address_path_has_suffix(address: LegalAddress, target: LegalAddress) -> bool:
    """Match path steps as in public suffix lookup; distinct occurrences still count separately."""
    return address.path[-len(target.path) :] == target.path


def resolve_address(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    provision: str,
    *,
    as_of: str | None = None,
    query_type: Literal["governing", "in_force"] | None = None,
    territory: Any = None,
    base: IRStatute | None = None,
    statute_id: str | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
) -> AddressResolution:
    """Resolve an address exactly or by unique suffix, never by arbitrary order."""

    target = _parse_addr(provision)
    if target is None:
        return AddressResolution(resolution_status="invalid_address", requested=provision)
    timeline = timelines.get(target)
    if timeline is not None:
        return _guard_resolved_public_selection(
            AddressResolution(
                resolution_status="resolved",
                requested=provision,
                address=target,
                timeline=timeline,
                mode="exact",
            ),
            timelines=timelines,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            base=base,
            statute_id=statute_id,
            admission_context=admission_context,
            required_effect_influence_account=required_effect_influence_account,
        )
    candidates = tuple(address for address in timelines if _address_path_has_suffix(address, target))
    if len(candidates) == 1:
        address = candidates[0]
        return _guard_resolved_public_selection(
            AddressResolution(
                resolution_status="resolved",
                requested=provision,
                address=address,
                timeline=timelines[address],
                mode="unique_suffix",
            ),
            timelines=timelines,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            base=base,
            statute_id=statute_id,
            admission_context=admission_context,
            required_effect_influence_account=required_effect_influence_account,
        )
    if candidates:
        return AddressResolution(
            resolution_status="ambiguous_address",
            requested=provision,
            candidates=tuple(sorted(candidates, key=str)),
        )
    return AddressResolution(
        resolution_status="address_not_found",
        requested=provision,
        suggestions=_nearby_address_suggestions(timelines, target),
    )


def resolve_address_for_query(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    provision: str,
    *,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: Any,
    base: IRStatute | None = None,
    statute_id: str | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
) -> AddressResolution:
    """Resolve a public provision query with PIT-aware exact/suffix evidence.

    Exact matches normally win. A bare section timeline can, however, be a
    historical tombstone while the same provision's live timeline exists at its
    fully qualified chapter/part address. In that specific read-only seam case,
    prefer the unique live suffix candidate and report the resolution mode.
    Several live suffix candidates are ``ambiguous_address``; they are not
    collapsed onto the exact tombstone and not onto an arbitrary candidate.
    An empty live-suffix set keeps the exact tombstone.
    """

    resolution = resolve_address(
        timelines,
        provision,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        base=base,
        statute_id=statute_id,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    if resolution.resolution_status == "address_not_found" and base is not None:
        if statute_id is None:
            raise ValueError(
                "resolve_address_for_query requires statute_id to bind an "
                "attempted materialization to its response selector"
            )
        projected = _resolve_materialized_descendant_for_query(
            timelines,
            provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            base=base,
            statute_id=statute_id,
            admission_context=admission_context,
            required_effect_influence_account=required_effect_influence_account,
        )
        if projected.resolution is not None:
            return projected.resolution
        if projected.integrity is not None:
            # Conserve the attempted materialization's account onto the
            # original not-found outcome (suggestions preserved); a blocking
            # account overrides address_not_found downstream.
            return replace(resolution, materialization_integrity=projected.integrity)
    if resolution.resolution_status != "resolved" or resolution.address is None or resolution.timeline is None:
        return resolution
    target = _parse_addr(provision)
    if target is None or len(target.path) != 1 or target.path[0][0] != "section":
        return resolution
    if not _selected_timeline_is_tombstone_or_absent(
        resolution.timeline,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    ):
        return resolution
    suffix = target.path
    live_candidates = [
        address
        for address, timeline in timelines.items()
        if address != resolution.address
        and address.path[-len(suffix) :] == suffix
        and _selected_timeline_has_live_content(
            timeline,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )
    ]
    if not live_candidates:
        return resolution
    if len(live_candidates) > 1:
        return AddressResolution(
            resolution_status="ambiguous_address",
            requested=provision,
            candidates=tuple(sorted(live_candidates, key=str)),
        )
    address = live_candidates[0]
    return _guard_resolved_public_selection(
        AddressResolution(
            resolution_status="resolved",
            requested=provision,
            address=address,
            timeline=timelines[address],
            mode="unique_live_suffix_over_exact_tombstone",
        ),
        timelines=timelines,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        base=base,
        statute_id=statute_id,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )


@dataclass(frozen=True, slots=True)
class MaterializedDescendantResolution:
    """Typed embedded-descendant resolution outcome with its bound projection.

    ``integrity is None`` means no materialization was attempted; a blocking
    integrity with ``resolution is None`` means the query cannot be answered
    ``address_not_found`` — the degraded materialization could own the node.
    """

    resolution: AddressResolution | None
    integrity: BoundMaterializationIntegrity | None


def _resolve_materialized_descendant_for_query(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    provision: str,
    *,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: Any,
    base: IRStatute,
    statute_id: str,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
) -> MaterializedDescendantResolution:
    """Resolve a node owned by PIT materialization but absent as a root timeline.

    Some source folds own a whole chapter and retain only descendant timelines
    for later edits.  The public read seam must be able to address a section in
    that materialized tree, but it may not invent a section timeline or select
    a source by traversal order.  This helper therefore requires all of:

    * a body, ordinary legal address (no facet/compartment projection);
    * a fully materialized PIT result with no blocking degradation;
    * exactly one materialized address matching the requested exact/suffix path;
    * exactly one selected ancestor timeline whose content contains that node;
    * a unique latest contributor metadata row (ties with incompatible source
      metadata remain unresolved).

    The returned timeline is an ephemeral read carrier.  It never enters replay
    or the caller's timeline mapping; ``mode`` and the origin fields preserve
    the projection footing in the response.
    """

    target = _parse_addr(provision)
    if target is None or target.root is not None or target.special is not None:
        return MaterializedDescendantResolution(None, None)
    if not target.path or target.ordinals:
        return MaterializedDescendantResolution(None, None)

    materialized_result = materialize_pit_ex(
        dict(timelines),
        as_of=as_of,
        base=base,
        query_type=query_type,
        territory=str(territory) if territory is not None else None,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    clean_no_value = _bound_materialization_integrity(
        materialized_result,
        statute_id=statute_id,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        value_disposition="no_value",
    )
    if clean_no_value.projection.blocking:
        # The bound account is degraded: the derived projection already
        # carries value_disposition="withheld"; no embedded value may serve.
        return MaterializedDescendantResolution(None, clean_no_value)
    materialized_statute = materialized_result.statute

    materialized_candidates = tuple(
        (address, node)
        for address, node in _iter_statute_nodes_with_address(materialized_statute)
        if address.root is None and _address_path_has_suffix(address, target)
    )
    if not materialized_candidates:
        return MaterializedDescendantResolution(None, clean_no_value)
    if len(materialized_candidates) != 1:
        return MaterializedDescendantResolution(
            AddressResolution(
                resolution_status="ambiguous_address",
                requested=provision,
                candidates=tuple(sorted((address for address, _node in materialized_candidates), key=str)),
                mode="embedded_descendant_ambiguity",
                materialization_integrity=clean_no_value,
            ),
            clean_no_value,
        )

    materialized_address, materialized_node = materialized_candidates[0]
    ancestor_candidates: list[tuple[LegalAddress, ProvisionVersion]] = []
    for address, timeline in timelines.items():
        if address.root is not None or not materialized_address.has_path_prefix(address):
            continue
        selected = select_active_version_ex(
            timeline,
            as_of=as_of,
            query_type=query_type,
            territory=str(territory) if territory is not None else None,
        ).version
        if selected is None or selected.content is None or content_is_repeal_placeholder(selected.content):
            continue
        relative_path = materialized_address.path[len(address.path):]
        if resolve_tree(selected.content, relative_path) is not None:
            ancestor_candidates.append((address, selected))
    if not ancestor_candidates:
        return MaterializedDescendantResolution(None, clean_no_value)
    deepest_depth = max(len(address.path) for address, _version in ancestor_candidates)
    deepest = tuple(item for item in ancestor_candidates if len(item[0].path) == deepest_depth)
    if len(deepest) != 1:
        return MaterializedDescendantResolution(None, clean_no_value)
    origin_address, _origin_version = deepest[0]
    contributor = _latest_materialized_contributor(
        timelines,
        address=materialized_address,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    origin_version = deepest[0][1]
    if contributor is not None and _version_rank(contributor[1]) > _version_rank(origin_version):
        metadata_address, metadata_version = contributor
    else:
        metadata_address, metadata_version = origin_address, origin_version
    projected_version = replace(
        metadata_version,
        content=materialized_node,
        content_hash=irnode_content_hash(materialized_node),
    )
    projected_timeline = ProvisionTimeline(
        address=materialized_address,
        versions=(projected_version,),
    )
    embedded_integrity = _bound_materialization_integrity(
        materialized_result,
        statute_id=statute_id,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        value_disposition="embedded_projection",
    )
    guarded = _guard_resolved_public_selection(
        AddressResolution(
            resolution_status="resolved",
            requested=provision,
            address=materialized_address,
            timeline=projected_timeline,
            mode="embedded_descendant_projection",
            projection_origin_address=origin_address,
            projection_metadata_address=metadata_address,
            materialization_integrity=embedded_integrity,
        ),
        timelines=timelines,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        base=base,
        statute_id=statute_id,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    return MaterializedDescendantResolution(guarded, guarded.materialization_integrity)


def _version_rank(version: ProvisionVersion) -> tuple[str, str, int]:
    """Return the deterministic temporal/construction rank for one version."""

    return (version.effective, version.enacted, version.operation_sequence)


def _version_metadata_key(version: ProvisionVersion) -> tuple[Any, ...]:
    """Return source/selection metadata used to reject incompatible ties."""

    source = version.source
    source_key = (
        source.statute_id if source is not None else "",
        source.title if source is not None else "",
        source.enacted if source is not None else "",
        source.effective if source is not None else "",
        source.raw_text if source is not None else "",
        source.branch_id if source is not None else "",
        source.scenario_id if source is not None else "",
    )
    applicability = tuple(
        (predicate.dimension, tuple(sorted(predicate.includes)))
        for predicate in version.applicability
    )
    return (
        version.effective,
        version.enacted,
        version.expires,
        version.variant_kind,
        source_key,
        applicability,
    )


def _latest_materialized_contributor(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    *,
    address: LegalAddress,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: Any,
) -> tuple[LegalAddress, ProvisionVersion] | None:
    """Find the latest selected live descendant contributing to an address."""

    candidates: list[tuple[LegalAddress, ProvisionVersion]] = []
    for candidate_address, timeline in timelines.items():
        if (
            candidate_address.root is not None
            or candidate_address == address
            or not candidate_address.has_path_prefix(address)
        ):
            continue
        selected = select_active_version_ex(
            timeline,
            as_of=as_of,
            query_type=query_type,
            territory=str(territory) if territory is not None else None,
        ).version
        if selected is None or selected.content is None or content_is_repeal_placeholder(selected.content):
            continue
        candidates.append((candidate_address, selected))
    if not candidates:
        return None
    latest_rank = max(_version_rank(version) for _address, version in candidates)
    latest = tuple(item for item in candidates if _version_rank(item[1]) == latest_rank)
    if len({_version_metadata_key(version) for _address, version in latest}) != 1:
        return None
    return min(latest, key=lambda item: str(item[0]))


def _selected_timeline_is_tombstone_or_absent(
    timeline: ProvisionTimeline,
    *,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: Any,
) -> bool:
    selection = select_active_version_ex(
        timeline,
        as_of,
        query_type=query_type,
        territory=str(territory) if territory is not None else None,
    )
    version = selection.version
    return version is None or version.content is None or content_is_repeal_placeholder(version.content)


def _selected_timeline_has_live_content(
    timeline: ProvisionTimeline,
    *,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: Any,
) -> bool:
    return not _selected_timeline_is_tombstone_or_absent(
        timeline,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )


def _ordinary_checked_section_response(
    *, statute_id: str, provision: str, read: "_OrdinaryDatedSectionRead", include_ir: bool,
    status_stream: TextIO | None,
) -> dict[str, Any]:
    """Project the reviewed ordinary caller's checked value and optional attribution."""
    from lawvm.core.selected_legal_state_cut import (
        CheckedPermanentMaterializationRefusal,
        _account_checked_permanent_cut,
        _verify_checked_permanent_section_account,
    )
    from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole
    from lawvm.finland.checked_permanent_section_read import (
        CheckedPermanentSectionUnavailable,
        _checked_section_winner,
        _require_checked_conditioned_original,
    )
    from lawvm.finland.replay_entrypoint import _attempt_checked_dated_replay, _receive_checked_dated_whole_work
    from lawvm.finland.replay_products import checked_replace_source_locator_provider
    from lawvm.finland.replay_request import ReplayXmlRequest

    work_id, as_of, address = read.work_id, read.instant, read.address
    request = ReplayXmlRequest(
        parent_id=work_id, mode="legal_pit", as_of=as_of, quiet=True,
        _ordinary_cli_bound_amendment_policy=True, _ordinary_dated_section_read=read,
    )
    try:
        result = _attempt_checked_dated_replay(request=request)
        checked = _receive_checked_dated_whole_work(result, request=request) if result is not None else None
        if checked is None or result is None:
            raise CheckedPermanentSectionUnavailable("checked_dated_cut_unavailable")
        selected_request, outcome = checked.request, checked.selection
        subject = selected_request.receiving_subject
        assert subject is not None  # The dated receiver checked the exact history binding.
        loci = [row for row in outcome.cut.loci if row.address == address]
        section, output = _checked_section_winner(
            loci, subject.compiled.finish_bundle.produced_version_population.rows, outcome.value.body,
        )
        accepted = _verify_checked_permanent_section_account(
            selected_request, outcome, address=address, output=output, section=section,
            candidate=_account_checked_permanent_cut(selected_request, outcome),
        )
        if read.requires_conditioned_original_proof:
            (locus,) = loci  # The winner lookup and Core verified this exact locus.
            _require_checked_conditioned_original(checked, result=result, intent=read, locus=locus, output=output)
    except (CheckedPermanentSectionUnavailable, CheckedPermanentMaterializationRefusal) as refusal:
        return _checked_permanent_section_refusal(
            statute_id=statute_id, work_id=work_id, provision=provision,
            address=address, as_of=as_of, include_ir=include_ir, refusal=refusal,
        )

    # Attribution derives from this attempt's captured original or installed write.
    # Its unavailability does not contradict the separately verified value.
    source_xml = None
    committed_locator = None
    if output.output_role is TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED:
        def source_xml(source_work: str) -> bytes | None:
            return checked.main_original.owned_bytes if source_work == work_id else None
    else:
        committed_locator = checked_replace_source_locator_provider(result.products, checked.run_account.source_read_results)
    assert outcome.value.title is not None  # Core checked the retained original title.
    payload = _render_checked_permanent_section(
        statute_id=statute_id, provision=provision, address=address, as_of=as_of, include_ir=include_ir,
        account=accepted.account, selection=accepted.selection, disposition=accepted.value_disposition,
        title=outcome.value.title.text, base=subject.base,
        source_xml=source_xml, committed_locator=committed_locator,
    )
    # Keep checked refusals on the diagnostic path, without a progress line.
    _emit_replay_progress(statute_id, status_stream)
    return payload


def _checked_permanent_section_response(
    *, statute_id: str, provision: str, read: "_StockSectionRead", include_ir: bool,
) -> "dict[str, Any] | _BoundOutsidePermanentSectionProfile":
    """Render the bounded stock CLI read from its one checked whole-work attempt."""
    from lawvm.core.selected_legal_state_cut import (
        CheckedPermanentMaterializationRefusal,
        _account_checked_permanent_cut,
        _verify_checked_permanent_section_account,
    )
    from lawvm.core.timeline_occurrence import TimelineProducedVersionOutputRole
    from lawvm.finland.checked_permanent_section_read import (
        CheckedPermanentSectionUnavailable,
        OutsidePermanentSectionProfile,
        _BoundOutsidePermanentSectionProfile,
        _CheckedOriginalCommencementAbsence,
        _CheckedPermanentSectionMiss,
        _read_checked_permanent_section,
    )

    work_id, as_of, address = read.work_id, read.instant, read.address
    try:
        checked = _read_checked_permanent_section(read)
        admitted = read._pre_commencement.decision
        # Compare with what assembly retained on this attempt, not with a binding
        # or base assertion carried by the result under review.
        if (admitted is None or checked is not admitted or admitted.read is not read) and (
            admitted is not None
            or type(checked) is _CheckedOriginalCommencementAbsence
            or (isinstance(checked, _BoundOutsidePermanentSectionProfile)
                and checked.reason is OutsidePermanentSectionProfile.ORIGINAL_ADDRESS_NOT_ESTABLISHED)
        ):
            return _checked_permanent_section_refusal(
                statute_id=statute_id, work_id=work_id, provision=provision,
                address=None, as_of=as_of, include_ir=include_ir,
                refusal=CheckedPermanentSectionUnavailable("checked_commencement_absence_evidence_unavailable"),
            )
        if type(checked) is _CheckedOriginalCommencementAbsence:
            return _checked_commencement_absence_response(
                checked, read=read, statute_id=statute_id, provision=provision, include_ir=include_ir,
            )
        if isinstance(checked, _BoundOutsidePermanentSectionProfile):
            return checked
        if type(checked) is _CheckedPermanentSectionMiss:
            return _checked_permanent_miss_response(
                checked, read=read, statute_id=statute_id, provision=provision, include_ir=include_ir,
            )
        request, outcome = checked.read.request, checked.read.selection
        accepted = _verify_checked_permanent_section_account(
            request, outcome, address=address, output=checked.output, section=checked.section,
            candidate=_account_checked_permanent_cut(request, outcome),
        )
    except (CheckedPermanentSectionUnavailable, CheckedPermanentMaterializationRefusal) as refusal:
        return _checked_permanent_section_refusal(
            statute_id=statute_id, work_id=work_id, provision=provision,
            address=address, as_of=as_of, include_ir=include_ir, refusal=refusal,
        )

    assert request.receiving_subject is not None and outcome.value.title is not None
    source_xml = None
    committed_locator = None
    if checked.output.output_role is TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED:
        def source_xml(source_work: str) -> bytes | None:
            return checked.read.context.operative_body_xml_bytes if source_work == work_id else None
    else:
        def committed_locator(target: LegalAddress, version: ProvisionVersion) -> SourceLocator | None:
            return checked.locator if target == address and version is checked.output.final_version else None
    return _render_checked_permanent_section(
        statute_id=statute_id, provision=provision, address=address, as_of=as_of, include_ir=include_ir,
        account=accepted.account, selection=accepted.selection, disposition=accepted.value_disposition,
        title=outcome.value.title.text, base=request.receiving_subject.base,
        source_xml=source_xml, committed_locator=committed_locator,
    )


def _checked_commencement_absence_response(
    absence: "_CheckedOriginalCommencementAbsence",
    *,
    read: "_StockSectionRead",
    statute_id: str,
    provision: str,
    include_ir: bool,
) -> dict[str, Any]:
    """Project the checked original without a selected cut or materialization."""
    from lawvm.finland.checked_permanent_section_read import CheckedPermanentSectionUnavailable

    address, as_of = read.address, read.instant
    title = absence.base.value.title
    if title is None:
        raise CheckedPermanentSectionUnavailable("checked_commencement_absence_title_unavailable")
    include_identity = SPEC_VERSION == DRAFT_SPEC_VERSION
    query = _query_payload(
        statute_id=statute_id, provision=provision, as_of=as_of, query_type="governing", territory=None,
    )
    lineage = _lineage_payload(
        jurisdiction="fi", statute_id=statute_id, address=address, migration_events=(), as_of=as_of,
    )
    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "spec_version": SPEC_VERSION,
        "jurisdiction": "fi",
        "statute_id": statute_id,
        "title": title.text,
        "provision_status": "absent",
        "query": query,
        "resolved_address": _address_wire(address, include_identity=include_identity),
        "lineage": lineage,
        "address_match": {
            "requested": provision,
            "mode": "exact" if str(address) == provision else "unique_suffix",
        },
        "selection": None,
        "version": None,
        "hashes": _hash_payload(
            payload_status="absent", statute_id=statute_id, jurisdiction="fi", query=query,
            address=address, lineage=lineage, version=None, content_hash="",
            include_address_identity=include_identity,
        ),
        "text": _text_payload(None),
        "source": None,
        "source_locator": absence.locator.to_dict(),
        "source_locator_status": "canonical_document_locator",
        "engine": _engine_payload(),
        "base": {"statute_id": read.work_id, "title": title.text},
    }
    if include_ir:
        payload["ir"] = None
    return payload


def _checked_permanent_miss_response(
    checked: "_CheckedPermanentSectionMiss", *, read: "_StockSectionRead", statute_id: str, provision: str,
    include_ir: bool,
) -> dict[str, Any]:
    """Prove and render a miss, or withhold it without claiming resolution."""
    from lawvm.core.address_closed_legal_state import project_address_closed_value_to_ir_statute
    from lawvm.core.selected_legal_state_cut import (
        CheckedPermanentMaterializationRefusal,
        _account_checked_permanent_cut,
        _verify_checked_permanent_cut_account,
        _withheld_checked_materialization_account,
    )
    from lawvm.finland.checked_permanent_section_read import (
        CheckedPermanentSectionUnavailable,
        _is_direct_section,
        _require_source_binding,
    )
    from lawvm.finland.statute_id import engine_statute_id
    from lawvm.finland.transparent_direct_section_family_assembly import _declared_binding

    custody = checked.custody
    request, outcome = checked.read.request, checked.read.selection
    address, as_of = read.address, read.instant
    resolution = AddressResolution(resolution_status="materialization_unverified", requested=provision)
    breaks: tuple[TimelineBreak, ...] = ()
    title = ""
    try:
        if (
            custody.stock_section_read is not read or custody.stock_source_binding is None
            or custody.request is not request or custody.outcome is not outcome
            or custody.context is not checked.read.context or custody.original is not checked.read.original
            or request.work_id != read.work_id or request.instant != as_of
            or engine_statute_id(statute_id) != read.work_id or _parse_addr(provision) != address
            or not _is_direct_section(address)
        ):
            raise CheckedPermanentSectionUnavailable("checked_permanent_miss_request_binding_unavailable")
        _require_source_binding(
            evaluated=custody.stock_source_binding,
            expected=_declared_binding(work_id=read.work_id, payload=custody.context.operative_body_xml_bytes),
        )
        # Window evidence is scoped to the request date. An unknown target
        # cannot establish disjointness. Coverage is checked separately below.
        breaks = sorted_breaks(
            item for item in timeline_breaks_from_findings(checked.read.run_account.findings)
            if (item.scope != "window" or break_governs_as_of(item, as_of))
            and (
                item.scope == "statute" or (item.target_address is None and not item.target_section)
                or break_matches_address(item, address, unresolved_suffix=True)
            )
        )
        receiving = request.receiving_subject
        if receiving is None:
            raise CheckedPermanentSectionUnavailable("checked_permanent_miss_population_unavailable")
        timelines = receiving.serving_timelines
        # For this direct selector, a suffix includes an exact match. Check
        # both populations: a forest node may have no timeline, and a
        # timeline may name a nonselected node.
        if any(_address_path_has_suffix(member, address) for member in timelines):
            raise CheckedPermanentSectionUnavailable("checked_permanent_miss_address_in_timelines")
        try:
            statute = project_address_closed_value_to_ir_statute(outcome.value)
        except (TypeError, ValueError) as exc:
            raise CheckedPermanentSectionUnavailable("checked_permanent_base_or_assembled_value") from exc
        if any(
            _address_path_has_suffix(member, address)
            for member, _node in _iter_statute_nodes_with_address(statute, preserve_compartment_roots=True)
        ):
            raise CheckedPermanentSectionUnavailable("checked_permanent_miss_address_in_forest")

        candidate = _account_checked_permanent_cut(request, outcome)
        _verify_checked_permanent_cut_account(request, outcome, candidate=candidate)
        if receiving.original.expected_population.selection_residuals or checked.migration_events:
            raise CheckedPermanentSectionUnavailable("checked_permanent_miss_evidence_projection_unavailable")
        resolution = replace(resolution, resolution_status="address_not_found")
        try:
            integrity = _bound_materialization_integrity(
                candidate.account, statute_id=statute_id, as_of=as_of, query_type="governing", territory=None,
                value_disposition="no_value",
            )
        except (TypeError, ValueError) as exc:
            raise CheckedPermanentSectionUnavailable("checked_permanent_miss_evidence_projection_unavailable") from exc
        if not breaks:
            resolution = replace(resolution, suggestions=_nearby_address_suggestions(timelines, address))
        title = statute.title
    except (CheckedPermanentSectionUnavailable, CheckedPermanentMaterializationRefusal) as refusal:
        integrity = _bound_materialization_integrity(
            _withheld_checked_materialization_account(work_id=read.work_id, as_of=as_of, refusal=refusal),
            statute_id=statute_id, as_of=as_of, query_type="governing", territory=None, value_disposition="withheld",
        )
    payload = _unresolved_response(
        resolution=replace(resolution, materialization_integrity=integrity), migration_events=(), relevant_breaks=breaks,
        statute_id=statute_id, jurisdiction="fi", title=title, as_of=as_of, query_type="governing", territory=None,
        query=_query_payload(statute_id=statute_id, provision=provision, as_of=as_of, query_type="governing", territory=None),
        spec_version=SPEC_VERSION,
    )
    if include_ir and integrity.account.is_degraded:
        payload["ir"] = None
    return payload


def _checked_permanent_section_refusal(
    *, statute_id: str, work_id: str, provision: str, address: LegalAddress | None, as_of: str, include_ir: bool,
    refusal: ValueError,
) -> dict[str, Any]:
    from lawvm.core.selected_legal_state_cut import _withheld_checked_materialization_account

    account = _withheld_checked_materialization_account(work_id=work_id, as_of=as_of, refusal=refusal)
    if address is None:
        integrity = _bound_materialization_integrity(
            account, statute_id=statute_id, as_of=as_of, query_type="governing", territory=None,
            value_disposition="withheld",
        )
        payload = _unresolved_response(
            resolution=AddressResolution(
                resolution_status="materialization_unverified", requested=provision, materialization_integrity=integrity,
            ),
            migration_events=(), relevant_breaks=(), statute_id=statute_id, jurisdiction="fi", title="",
            as_of=as_of, query_type="governing", territory=None,
            query=_query_payload(statute_id=statute_id, provision=provision, as_of=as_of, query_type="governing", territory=None),
            spec_version=SPEC_VERSION,
        )
        if include_ir:
            payload["ir"] = None
        return payload
    return _render_checked_permanent_section(
        statute_id=statute_id, provision=provision, address=address, as_of=as_of, include_ir=include_ir,
        account=account, selection=None, disposition="withheld",
    )


def _render_checked_permanent_section(
    *, statute_id: str, provision: str, address: LegalAddress, as_of: str, include_ir: bool,
    account: MaterializationAccount, selection: VersionSelectionResult | None,
    disposition: Literal["equal_no_substitution", "withheld"],
    title: str = "", base: IRStatute | None = None,
    source_xml: Callable[[str], bytes | None] | None = None,
    committed_locator: CommittedSourceLocatorProvider | None = None,
) -> dict[str, Any]:
    integrity = _bound_materialization_integrity(
        account, statute_id=statute_id, as_of=as_of, query_type="governing", territory=None,
        value_disposition=disposition,
    )
    return _selected_response(
        timelines={}, selection=selection,
        resolution=AddressResolution(
            resolution_status="resolved", address=address, requested=provision,
            mode="exact", materialization_integrity=integrity,
        ),
        migration_events=(), statute_id=statute_id, jurisdiction="fi",
        query=_query_payload(statute_id=statute_id, provision=provision, as_of=as_of, query_type="governing", territory=None),
        include_ir=include_ir, title=title, base=base, source_xml_provider=source_xml,
        committed_source_locator_provider=committed_locator, spec_version=SPEC_VERSION,
    )


def _selected_response(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    selection: VersionSelectionResult | None,
    resolution: AddressResolution,
    migration_events: tuple[MigrationEvent, ...],
    statute_id: str,
    jurisdiction: str,
    query: dict[str, Any],
    include_ir: bool,
    title: str,
    base: IRStatute | None,
    overlay: FixedTermSeamOverlay | None = None,
    timeline_broken_at: dict[str, Any] | None = None,
    timeline_integrity: dict[str, Any] | None = None,
    timeline_blocking: bool = False,
    temporal_schedule_deltas: tuple[TemporalScheduleDelta, ...] = (),
    findings: tuple[Finding, ...] = (),
    source_xml_provider: Callable[[str], bytes | None] | None = None,
    committed_source_locator_provider: CommittedSourceLocatorProvider | None = None,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
    spec_version: ProvisionStateSpecVersion,
) -> dict[str, Any]:
    include_identity = spec_version == DRAFT_SPEC_VERSION
    address = _require_address(resolution)
    version = selection.version if selection is not None else None
    # Fixed-term overlay only fires when a live version would otherwise be
    # selected, so past the bound the seam must not expose live content.
    expired = overlay is not None and overlay.disposition is ValidityDisposition.EXPIRED
    blocked = overlay is not None and overlay.disposition is ValidityDisposition.UNRESOLVED
    payload_version = None if (expired or blocked or timeline_blocking) else version
    content_derivation: dict[str, Any] | None = None
    materialization = resolution.materialization_integrity
    # A bound read has already accounted for whole-work materialization.
    # Embedded descendants also carry their own projection metadata.
    materialized_target_absent = False
    if payload_version is not None and materialization is None and resolution.mode != "embedded_descendant_projection":
        projection = _materialized_payload_version(
            timelines=timelines,
            base=base,
            address=address,
            version=payload_version,
            as_of=str(query["as_of"]),
            query_type=_query_type_literal(str(query["query_type"])),
            territory=query.get("territory"),
            statute_id=statute_id,
            admission_context=admission_context,
            required_effect_influence_account=required_effect_influence_account,
        )
        if projection.integrity is not None:
            materialization = projection.integrity
        if projection.integrity is not None and projection.version is None:
            # Clean-account target absence: the authoritative materialized
            # tree supplies no node at the selected address. The existing
            # non-selected target-resolution outcome is emitted below; the
            # unreconciled timeline version is never served.
            materialized_target_absent = True
        payload_version = projection.version
        content_derivation = projection.content_derivation
    materialization_wire: dict[str, Any] | None = None
    if materialization is not None:
        # Derivation + wire-relation check before status selection and hash
        # construction: a projection that does not stand in the exact
        # derivation relation to its selector-bound core account — or a
        # carrier whose bound bytes are not the canonical serialization of
        # that verified projection — can neither select a status nor enter
        # the hash preimage. The returned decoded value is the ONE admitted
        # wire that both the hash and the emission consume.
        materialization_wire = _verify_materialization_projection(
            materialization.account,
            materialization.projection,
            statute_id=statute_id,
            as_of=str(query["as_of"]),
            query_type=str(query["query_type"]),
            territory=query.get("territory"),
            wire_json=materialization.wire_json,
        )
    # Status is decided from the VERIFIED bound account, never from an
    # overridable projection property.
    materialization_blocking = (
        materialization is not None and materialization.account.is_degraded
    )
    if selection is None and not materialization_blocking:
        raise ValueError("a response without a selection requires a blocking materialization account")
    if materialization_blocking:
        # A blocking whole-statute materialization withholds the asserted
        # value entirely: never fall back to the originally selected
        # composite version, and never serve substituted content.
        payload_version = None
        content_derivation = None
    content_hash = _content_hash(payload_version)
    if materialization_blocking:
        # Materialization refusal takes precedence over the other non-value
        # status labels; their evidence stays conserved on the payload.
        status = "materialization_unverified"
    elif timeline_blocking:
        # A governing timeline break makes ANY selection outcome unprovable —
        # the compiled timeline this selection ran over is itself unproven at
        # as_of. Never read as a legal fact.
        status = "timeline_unverified"
    elif expired:
        status = "expired"
    elif blocked:
        status = "expiry_unverified"
    elif materialized_target_absent:
        # The existing non-selected target-resolution outcome: the CLEAN
        # materialized whole-statute state supplies no active node at the
        # selected address at as_of.
        status = "absent"
    else:
        assert selection is not None
        status = "selected" if version is not None else selection.selection_status
    expiry_block = _expiry_block(overlay, statute_id, address)
    lineage = _lineage_payload(
        jurisdiction=jurisdiction,
        statute_id=statute_id,
        address=address,
        migration_events=migration_events,
        as_of=query["as_of"],
    )
    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "spec_version": spec_version,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "title": title,
        "provision_status": status,
        "query": query,
        "resolved_address": _address_wire(address, include_identity=include_identity),
        "lineage": lineage,
        "address_match": {
            "requested": resolution.requested,
            "mode": resolution.mode
            or ("exact" if str(address) == resolution.requested else "unique_suffix"),
        },
        "selection": _selection_payload(selection, include_identity=include_identity) if selection is not None else None,
        "version": _version_payload(payload_version, content_state_override=("expired" if expired else None)),
        "hashes": _hash_payload(
            payload_status=status,
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            query=query,
            address=address,
            lineage=lineage,
            version=payload_version,
            content_hash=content_hash,
            expiry=expiry_block,
            content_state_override=("expired" if expired else None),
            timeline_broken_at=timeline_broken_at,
            timeline_integrity=timeline_integrity,
            materialization_integrity=materialization_wire,
            include_address_identity=include_identity,
        ),
        "text": _text_payload(payload_version),
        "source": _source_payload(payload_version),
        "source_locator": None if selection is None else _source_locator_payload(
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            address=address,
            version=payload_version,
            source_xml_provider=source_xml_provider,
            committed_source_locator_provider=committed_source_locator_provider,
        ),
        "engine": _engine_payload(),
    }
    if expiry_block is not None:
        if expired:
            if overlay is None:
                raise AssertionError("invariant violated: overlay is not None")
            payload["expires"] = overlay.expires_on
            payload["valid_until"] = overlay.valid_until
        payload["expiry"] = expiry_block
    if timeline_integrity is not None:
        payload["timeline_broken_at"] = timeline_broken_at
        payload["timeline_integrity"] = timeline_integrity
    if materialization is not None:
        # Every attempted whole-statute materialization emits its projection,
        # clean or blocking, and the complete projection enters the hash —
        # hash and emission consume the SAME verifier-admitted decoded value
        # (proved against the bind-time canonical bytes above).
        payload["materialization_integrity"] = materialization_wire
    temporal_schedule = _temporal_schedule_payload(
        _relevant_temporal_schedule_deltas(
            temporal_schedule_deltas,
            address=address,
            as_of=query["as_of"],
            version=payload_version if status == "selected" else None,
        ),
        include_identity=include_identity,
    )
    if temporal_schedule is not None:
        payload["temporal_schedule"] = temporal_schedule
    diagnostics = _selected_diagnostics(
        findings,
        version=payload_version,
        address=address,
    )
    if diagnostics:
        payload["diagnostics"] = diagnostics
    if resolution.mode == "embedded_descendant_projection" and payload_version is not None:
        if resolution.projection_origin_address is None:
            raise AssertionError("invariant violated: resolution.projection_origin_address is not None")
        if resolution.projection_metadata_address is None:
            raise AssertionError("invariant violated: resolution.projection_metadata_address is not None")
        content_derivation = {
            "mode": "pit_materialized_embedded_descendant",
            "hash_role": "included_in_content_hash_and_derived_state_hash",
            "address": _address_wire(address),
            "origin_address": _address_wire(resolution.projection_origin_address),
            "metadata_source_address": _address_wire(resolution.projection_metadata_address),
            "metadata_source_statute": (
                payload_version.source.statute_id
                if payload_version.source is not None
                else None
            ),
            "selection_basis": (
                "unique_materialized_address_and_selected_ancestor; "
                "latest compatible selected contributor metadata"
            ),
        }
    if content_derivation is not None:
        payload["content_derivation"] = content_derivation
    payload["source_locator_status"] = (
        "canonical_document_locator" if payload["source_locator"] is not None else "unavailable_no_source"
    )
    if include_ir:
        payload["ir"] = _ir_payload(payload_version)
    if base is not None:
        payload["base"] = {
            "statute_id": base.statute_id,
            "title": base.title,
        }
    return payload


def _query_type_literal(value: str) -> Literal["governing", "in_force"]:
    if value == "in_force":
        return "in_force"
    return "governing"


MaterializationCauseScopeKind = Literal[
    "timeline_issue",
    "missing_scope",
    "missing_coverage_certificate",
]


def _cause_address_wire(address: LegalAddress) -> dict[str, Any]:
    """Project EVERY identity-bearing LegalAddress discriminator.

    Mirrors Core's full address projection (`path`, `special`, `ordinals`,
    `root`, `text`): two addresses differing only in an ordinal or a
    compartment root are distinct legal identities and must never collide
    on the wire or in the hash preimage. Exact-type gate: a subclass could
    render differently between hashing and emission.
    """
    if type(address) is not LegalAddress:
        raise TypeError("cause address must be exactly LegalAddress")
    return {
        "path": [{"kind": kind, "label": label} for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [
            {"path_index": index, "ordinal": ordinal}
            for index, ordinal in address.ordinals
        ],
        "root": address.root,
        "text": str(address),
    }


@dataclass(frozen=True, slots=True)
class MaterializationBlockingCause:
    """One typed cause that blocks reliance on a whole-statute materialization."""

    rule_id: str
    scope_kind: MaterializationCauseScopeKind
    address: LegalAddress | None = None

    def to_wire(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "scope_kind": self.scope_kind,
            "address": (
                _cause_address_wire(self.address) if self.address is not None else None
            ),
        }

MATERIALIZATION_INTEGRITY_PROJECTION_SCHEMA = (
    "lawvm.materialization_integrity_projection.v1"
)

# Selector fields are ALIASED to hash-committed top-level response members,
# never repeated inside the projection; this binding descriptor names the
# alias targets and is itself hash-committed with the projection.
MATERIALIZATION_SELECTOR_BINDING: tuple[tuple[str, str], ...] = (
    ("statute_id", "statute_id"),
    ("as_of", "query.as_of"),
    ("query_type", "query.query_type"),
    ("territory", "query.territory"),
)

_BLOCKING_RESIDUAL_SCOPE_KIND_ROWS: dict[str, MaterializationCauseScopeKind] = {
    MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON: "missing_scope",
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON: "missing_coverage_certificate",
}
_MATERIALIZATION_BLOCKING_RESIDUAL_SCOPE_KINDS: Mapping[
    str, MaterializationCauseScopeKind
] = MappingProxyType(_BLOCKING_RESIDUAL_SCOPE_KIND_ROWS)

@dataclass(frozen=True, slots=True)
class MaterializationAccountLedgerDisposition:
    """One typed omission-ledger row for one core-account field."""

    kind: Literal[
        "SERIALIZED_EXACTLY",
        "SUMMARIZED_IN",
        "ALIASED_TO_TOP_LEVEL",
        "OMITTED_NON_RELIANCE",
    ]
    targets: tuple[str, ...] = ()


# Per-field disposition of every canonical core ``MaterializationAccount``
# member, including the derived ``init=False`` projections. Dispositions are
# closed (DETAIL_SURFACE_ONLY and NOT_APPLICABLE_TO_PROJECTION are reserved
# and currently unused). Omitted evidence remains conserved in core; the seam
# does not claim it traveled outward. The completeness ratchet reflects over
# the core dataclass and fails on any undispositioned present-or-future field
# and on any target that is not a real projection member / aliased query
# member.
_D = MaterializationAccountLedgerDisposition
_MATERIALIZATION_ACCOUNT_LEDGER: Mapping[str, MaterializationAccountLedgerDisposition] = (
    MappingProxyType(
        {
            "materialization_status": _D(
                "SUMMARIZED_IN", ("blocking_status", "blocking_causes")
            ),
            "statute_id": _D("ALIASED_TO_TOP_LEVEL", ("statute_id",)),
            "as_of": _D("ALIASED_TO_TOP_LEVEL", ("query.as_of",)),
            "query_type": _D("ALIASED_TO_TOP_LEVEL", ("query.query_type",)),
            "territory": _D("ALIASED_TO_TOP_LEVEL", ("query.territory",)),
            "required_dimensions": _D("SERIALIZED_EXACTLY", ("required_dimensions",)),
            "ambiguous_addresses": _D("SERIALIZED_EXACTLY", ("ambiguous_addresses",)),
            "issues": _D("SUMMARIZED_IN", ("blocking_causes",)),
            "certificate": _D("SUMMARIZED_IN", ("coverage_status",)),
            "tombstones": _D("OMITTED_NON_RELIANCE"),
            "temporary_expiry_presence_account": _D("OMITTED_NON_RELIANCE"),
            "residuals": _D("SUMMARIZED_IN", ("blocking_causes",)),
            "is_degraded": _D("SERIALIZED_EXACTLY", ("blocking_status",)),
            "blocking_rule_ids": _D("SUMMARIZED_IN", ("blocking_causes",)),
        }
    )
)
del _D


@dataclass(frozen=True, slots=True)
class MaterializationIntegrityProjection:
    """Named lossy projection of one selector-bound core account.

    Core's ``MaterializationAccount`` remains the sole owner of
    materialization status, selectors, issues, residuals, ambiguity,
    coverage, and degradation. This carrier serializes only the seam's
    reliance proposition and is derived — never independently recomputed —
    from the bound account (``_MATERIALIZATION_ACCOUNT_LEDGER`` dispositions
    every core field). It is emitted and hash-committed on EVERY attempted
    whole-statute materialization, clean or blocking;
    ``provision_status == "selected"`` requires ``blocking_status == "clean"``.
    """

    blocking_status: Literal["blocking", "clean"]
    value_disposition: Literal[
        "substituted",
        "equal_no_substitution",
        "embedded_projection",
        "no_value",
        "withheld",
    ]
    blocking_causes: tuple[MaterializationBlockingCause, ...]
    required_dimensions: tuple[str, ...]
    # Preserved ambiguous addresses, projected on EVERY account shape (the
    # core preserves ambiguity even without a missing-scope owner, e.g. under
    # degraded_timeline_issues): serialized exactly, never silently dropped,
    # never invented into a blocker.
    ambiguous_addresses: tuple[LegalAddress, ...]
    coverage_status: Literal["present", "absent"]
    projection_schema: str = MATERIALIZATION_INTEGRITY_PROJECTION_SCHEMA
    selector_binding: tuple[tuple[str, str], ...] = MATERIALIZATION_SELECTOR_BINDING

    @property
    def blocking(self) -> bool:
        return self.blocking_status == "blocking"

    def to_wire(self) -> dict[str, Any]:
        return {
            "projection_schema": self.projection_schema,
            "blocking_status": self.blocking_status,
            "value_disposition": self.value_disposition,
            "blocking_causes": [cause.to_wire() for cause in self.blocking_causes],
            "required_dimensions": list(self.required_dimensions),
            "ambiguous_addresses": [
                _cause_address_wire(address) for address in self.ambiguous_addresses
            ],
            "coverage_status": self.coverage_status,
            "selector_binding": dict(self.selector_binding),
        }


@dataclass(frozen=True, slots=True)
class BoundMaterializationIntegrity:
    """A selector-bound core account paired with its derived projection.

    The account never reaches the wire; it travels with the projection so
    every consumer of the carrier can re-verify the derivation relation
    before selecting a status or committing the projection into a hash.
    ``wire_json`` is the ONE canonical serialization, fixed at bind time
    under the closure-held witness codec (a divergence between the module
    codec and the witness refuses at bind, so rebinding a serialization
    helper cannot silently change the bytes). There is deliberately no
    decoded-view convenience member: the only admitted decoded value is
    the one the closure-held verifier returns after re-proving the
    wire_json-to-projection relation at the consumption site.
    """

    account: MaterializationAccount
    projection: MaterializationIntegrityProjection
    wire_json: str


def _address_identity_key(address: LegalAddress | None) -> tuple[Any, ...]:
    """Deterministic FULL-identity order key: display text omits ordinals,
    so ordering must use every structural discriminator, never ``str()``."""
    if address is None:
        return (0, "", (), "", ())
    return (
        1,
        address.root or "",
        address.path,
        address.special.value if address.special is not None else "",
        address.ordinals,
    )


def _cause_sort_key(
    cause: MaterializationBlockingCause,
) -> tuple[str, str, tuple[Any, ...]]:
    return (cause.scope_kind, cause.rule_id, _address_identity_key(cause.address))


def _materialization_integrity_projection(
    account: MaterializationAccount,
    *,
    value_disposition: Literal[
        "substituted",
        "equal_no_substitution",
        "embedded_projection",
        "no_value",
        "withheld",
    ],
) -> MaterializationIntegrityProjection:
    """Derive the wire projection from the bound account — the only builder.

    Blocking causes map every blocking issue and blocking residual, and
    every preserved ambiguous address projects into the dedicated
    ``ambiguous_addresses`` member on EVERY account shape (ambiguity
    projects even when ``required_dimensions`` is empty and even without a
    missing-scope owner). Rows are canonically ordered with exact
    duplicates collapsed and distinct addresses preserved. An unmapped
    blocking residual fails loudly: silently dropping a blocking cause
    would be a second blocking policy.
    """
    causes: list[MaterializationBlockingCause] = []
    for issue in account.issues:
        if issue.blocking:
            causes.append(
                MaterializationBlockingCause(
                    rule_id=issue.rule_id,
                    scope_kind="timeline_issue",
                    address=issue.address,
                )
            )
    for residual in account.residuals:
        if not residual.blocking:
            continue
        scope_kind = _MATERIALIZATION_BLOCKING_RESIDUAL_SCOPE_KINDS.get(residual.reason)
        if scope_kind is None:
            raise ValueError(
                f"unmapped blocking materialization residual: {residual.reason}"
            )
        causes.append(
            MaterializationBlockingCause(
                rule_id=residual.reason,
                scope_kind=scope_kind,
                address=None,
            )
        )
    canonical = tuple(sorted(set(causes), key=_cause_sort_key))
    return MaterializationIntegrityProjection(
        blocking_status="blocking" if account.is_degraded else "clean",
        value_disposition="withheld" if account.is_degraded else value_disposition,
        blocking_causes=canonical,
        required_dimensions=tuple(account.required_dimensions),
        ambiguous_addresses=tuple(
            sorted(account.ambiguous_addresses, key=_address_identity_key)
        ),
        coverage_status="present" if account.certificate is not None else "absent",
    )


_PROJECTION_VALUE_DISPOSITIONS = frozenset(
    {
        "substituted",
        "equal_no_substitution",
        "embedded_projection",
        "no_value",
        "withheld",
    }
)
_PROJECTION_SCOPE_KINDS = frozenset(
    {"timeline_issue", "missing_scope", "missing_coverage_certificate"}
)


def _validate_exact_address_leaves(address: LegalAddress, *, member: str) -> None:
    """Exact-runtime-type gate over every LegalAddress leaf.

    Dataclass equality delegates the decisive comparison to leaf ``__eq__``,
    and Python gives a *subclass* right-operand priority — so a lying
    ``str``/``int`` subclass inside an untrusted carrier could compare equal
    to the canonical derivation and still serialize a different value.
    Every leaf must therefore be the exact primitive type before equality
    is allowed to prove anything.
    """
    if type(address) is not LegalAddress:
        raise TypeError(f"{member} address must be exactly LegalAddress")
    if type(address.path) is not tuple:
        raise TypeError(f"{member} address path must be a tuple")
    for step in address.path:
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
        ):
            raise TypeError(
                f"{member} address path steps must be exact (str, str) pairs"
            )
    if address.special is not None and type(address.special) is not FacetKind:
        raise TypeError(f"{member} address special must be exactly FacetKind or None")
    if type(address.ordinals) is not tuple:
        raise TypeError(f"{member} address ordinals must be a tuple")
    for pair in address.ordinals:
        if (
            type(pair) is not tuple
            or len(pair) != 2
            or type(pair[0]) is not int
            or type(pair[1]) is not int
        ):
            raise TypeError(
                f"{member} address ordinals must be exact (int, int) pairs"
            )
    if address.root is not None and type(address.root) is not str:
        raise TypeError(f"{member} address root must be exactly str or None")


def _validate_projection_exact_leaf_types(
    projection: MaterializationIntegrityProjection,
) -> None:
    """Exact-runtime-type gate over every projection leaf (see above)."""
    if type(projection.blocking_status) is not str or projection.blocking_status not in (
        "blocking",
        "clean",
    ):
        raise TypeError("projection blocking_status must be an exact closed string")
    if (
        type(projection.value_disposition) is not str
        or projection.value_disposition not in _PROJECTION_VALUE_DISPOSITIONS
    ):
        raise TypeError("projection value_disposition must be an exact closed string")
    if (
        type(projection.coverage_status) is not str
        or projection.coverage_status not in ("present", "absent")
    ):
        raise TypeError("projection coverage_status must be an exact closed string")
    if type(projection.projection_schema) is not str:
        raise TypeError("projection schema must be an exact str")
    if type(projection.blocking_causes) is not tuple:
        raise TypeError("projection blocking_causes must be a tuple")
    for cause in projection.blocking_causes:
        if type(cause) is not MaterializationBlockingCause:
            raise TypeError(
                "projection causes must be exactly MaterializationBlockingCause"
            )
        if type(cause.rule_id) is not str:
            raise TypeError("projection cause rule_id must be an exact str")
        if (
            type(cause.scope_kind) is not str
            or cause.scope_kind not in _PROJECTION_SCOPE_KINDS
        ):
            raise TypeError("projection cause scope_kind must be an exact closed string")
        if cause.address is not None:
            _validate_exact_address_leaves(cause.address, member="blocking cause")
    if type(projection.required_dimensions) is not tuple or any(
        type(d) is not str for d in projection.required_dimensions
    ):
        raise TypeError("projection required_dimensions must be exact strings")
    if type(projection.ambiguous_addresses) is not tuple:
        raise TypeError("projection ambiguous_addresses must be a tuple")
    for ambiguous in projection.ambiguous_addresses:
        _validate_exact_address_leaves(ambiguous, member="ambiguous")
    if type(projection.selector_binding) is not tuple or any(
        type(row) is not tuple
        or len(row) != 2
        or type(row[0]) is not str
        or type(row[1]) is not str
        for row in projection.selector_binding
    ):
        raise TypeError("projection selector_binding must be exact (str, str) rows")


def _build_materialization_binding() -> tuple[
    Callable[..., "dict[str, Any] | None"],
    Callable[..., BoundMaterializationIntegrity],
]:
    """Fix the derivation relation in ONE shared closure cell at import time.

    The verifier and the binder both consume the ``derive`` cell captured
    here; rebinding the module globals (``_materialization_integrity_projection``,
    ``_verify_materialization_projection``) after import cannot swap either
    side of the claimed relation. A def-time default or module alias is not
    enough: an alias read at call time is itself a rebindable decision
    surface at this waist. The closure also holds a WITNESS copy of the
    wire codec: the bind-time serialization must equal the module codec's
    output (divergence refuses fail-closed), and the resulting canonical
    JSON string — not any callable resolved later — is what hashing and
    emission consume. The JSON encode/decode primitives are captured here
    too, and the verifier re-proves the wire_json-to-projection relation
    at every consumption site, returning the ONE admitted decoded value.
    """
    derive = _materialization_integrity_projection
    encode_json = json.dumps
    decode_json = json.loads
    account_status_vocabulary = frozenset(get_args(MaterializationStatus))

    def _validate_account_exact_carrier_types(account: MaterializationAccount) -> None:
        """Exact-type gate over the account's behavior-bearing carriers.

        Core admits TimelineIssue/Residual/MaterializationCoverage
        subclasses through isinstance, and ``@final`` is not a runtime
        seal — a lying subclass could decide ``is_degraded``, the blocking
        cause population, coverage presence, or selector validity before
        any projection leaf exists to gate. Refuse them at this waist.
        """
        if type(account.issues) is not tuple:
            raise TypeError("account issues must be a tuple")
        for issue in account.issues:
            if type(issue) is not TimelineIssue:
                raise TypeError("account issues must be exactly TimelineIssue")
            if type(issue.kind) is not str:
                raise TypeError("account issue kinds must be exact str")
            if issue.address is not None:
                _validate_exact_address_leaves(issue.address, member="account issue")
        if type(account.residuals) is not tuple:
            raise TypeError("account residuals must be a tuple")
        for residual in account.residuals:
            if type(residual) is not Residual:
                raise TypeError("account residuals must be exactly Residual")
            if type(residual.reason) is not str:
                raise TypeError("account residual reasons must be exact str")
            if type(residual.blocking) is not bool:
                raise TypeError("account residual blocking must be exact bool")
        certificate = account.certificate
        if certificate is not None:
            if type(certificate) is not MaterializationCoverage:
                raise TypeError(
                    "account certificate must be exactly MaterializationCoverage"
                )
            if type(certificate.as_of) is not str or type(certificate.query_type) is not str:
                raise TypeError("certificate selector leaves must be exact str")
            if certificate.territory is not None and type(certificate.territory) is not str:
                raise TypeError("certificate territory must be exact str or None")
            if type(certificate.required_dimensions) is not tuple or any(
                type(d) is not str for d in certificate.required_dimensions
            ):
                raise TypeError("certificate required_dimensions must be exact strings")
        expiry_account = account.temporary_expiry_presence_account
        if expiry_account is not None:
            if type(expiry_account) is not TemporaryExpiryPresenceAccount:
                raise TypeError(
                    "account temporary-expiry presence must be exactly "
                    "TemporaryExpiryPresenceAccount"
                )
            for leaf_name, leaf in (
                ("work_id", expiry_account.work_id),
                ("as_of", expiry_account.as_of),
                ("expiry_horizon", expiry_account.expiry_horizon),
                ("query_type", expiry_account.query_type),
            ):
                if type(leaf) is not str:
                    raise TypeError(
                        f"temporary-expiry account {leaf_name} must be exact str"
                    )
            if expiry_account.territory is not None and type(expiry_account.territory) is not str:
                raise TypeError("temporary-expiry account territory must be exact str or None")
        if type(account.ambiguous_addresses) is not tuple:
            raise TypeError("account ambiguous_addresses must be a tuple")
        for ambiguous in account.ambiguous_addresses:
            _validate_exact_address_leaves(ambiguous, member="account ambiguous")
        if type(account.required_dimensions) is not tuple or any(
            type(d) is not str for d in account.required_dimensions
        ):
            raise TypeError("account required_dimensions must be exact strings")
        if type(account.materialization_status) is not str:
            raise TypeError("account materialization_status must be exact str")
        if account.materialization_status not in account_status_vocabulary:
            raise ValueError("account materialization_status is not a registered status")
        if type(account.is_degraded) is not bool:
            raise TypeError("account is_degraded must be exact bool")
        # Core derives is_degraded through the status leaf's own comparison
        # methods, so the stored value cannot witness its own derivation:
        # recompute the degradation relation from the exact-gated primitives
        # (mirrors MaterializationAccount.__post_init__).
        recomputed_degraded = (
            account.materialization_status != "materialized"
            or account.certificate is None
            or any(issue.blocking for issue in account.issues)
            or any(residual.blocking for residual in account.residuals)
        )
        if account.is_degraded is not recomputed_degraded:
            raise ValueError(
                "account is_degraded does not match the degradation relation "
                "recomputed from its exact-gated carriers"
            )

    def _witness_address_wire(address: LegalAddress) -> dict[str, Any]:
        if type(address) is not LegalAddress:
            raise TypeError("cause address must be exactly LegalAddress")
        return {
            "path": [{"kind": kind, "label": label} for kind, label in address.path],
            "special": address.special.value if address.special is not None else None,
            "ordinals": [
                {"path_index": index, "ordinal": ordinal}
                for index, ordinal in address.ordinals
            ],
            "root": address.root,
            "text": str(address),
        }

    def _witness_projection_wire(
        projection: MaterializationIntegrityProjection,
    ) -> dict[str, Any]:
        return {
            "projection_schema": projection.projection_schema,
            "blocking_status": projection.blocking_status,
            "value_disposition": projection.value_disposition,
            "blocking_causes": [
                {
                    "rule_id": cause.rule_id,
                    "scope_kind": cause.scope_kind,
                    "address": (
                        _witness_address_wire(cause.address)
                        if cause.address is not None
                        else None
                    ),
                }
                for cause in projection.blocking_causes
            ],
            "required_dimensions": list(projection.required_dimensions),
            "ambiguous_addresses": [
                _witness_address_wire(address)
                for address in projection.ambiguous_addresses
            ],
            "coverage_status": projection.coverage_status,
            "selector_binding": dict(projection.selector_binding),
        }

    def _verify(
        account: MaterializationAccount,
        projection: MaterializationIntegrityProjection,
        *,
        statute_id: str,
        as_of: str,
        query_type: str,
        territory: Any,
        wire_json: str | None = None,
    ) -> dict[str, Any] | None:
        """Deterministic account-to-projection derivation check.

        Runs on every materialization path before status selection and
        before hash construction: a forged or drifted projection can
        neither select a status nor enter the hash preimage. This
        validates the derivation relation against the single builder; it
        never recomputes a second blocking policy. Exact runtime types are
        required down to every primitive leaf (a lying subclass could
        answer differently to validation and use — including through
        reflected-operator priority inside dataclass equality), and the
        derivation primitive lives in a closure cell fixed at import.
        """
        if type(account) is not MaterializationAccount:
            raise TypeError("bound account must be exactly MaterializationAccount")
        if type(projection) is not MaterializationIntegrityProjection:
            raise TypeError(
                "projection must be exactly MaterializationIntegrityProjection"
            )
        _validate_projection_exact_leaf_types(projection)
        _validate_account_exact_carrier_types(account)
        # Exact-gate the ACCOUNT selector leaves before the binding
        # comparison: core admits str subclasses through isinstance, and a
        # lying left operand controls ordinary equality.
        for leaf_name, leaf in (
            ("statute_id", account.statute_id),
            ("as_of", account.as_of),
            ("query_type", account.query_type),
        ):
            if type(leaf) is not str:
                raise TypeError(f"account {leaf_name} must be an exact str")
        if account.territory is not None and type(account.territory) is not str:
            raise TypeError("account territory must be an exact str or None")
        if projection.projection_schema != MATERIALIZATION_INTEGRITY_PROJECTION_SCHEMA:
            raise ValueError("materialization projection schema mismatch")
        if projection.selector_binding != MATERIALIZATION_SELECTOR_BINDING:
            raise ValueError("materialization projection selector binding mismatch")
        territory_text = str(territory) if territory is not None else None
        if (
            account.statute_id != statute_id
            or account.as_of != as_of
            or account.query_type != query_type
            or account.territory != territory_text
        ):
            raise ValueError(
                "materialization account is not bound to the response selector"
            )
        if (projection.blocking_status == "blocking") != account.is_degraded:
            raise ValueError(
                "materialization projection blocking status diverges from the bound account"
            )
        if account.is_degraded and projection.value_disposition != "withheld":
            raise ValueError("blocking materialization must withhold its value")
        if not account.is_degraded and projection.value_disposition == "withheld":
            raise ValueError("clean materialization cannot claim a withheld value")
        expected = derive(account, value_disposition=projection.value_disposition)
        # The DERIVED side inherits the account's leaves: gate it exactly
        # like the supplied side, so no subclass leaf can decide the
        # equality from EITHER operand (fail-closed on a corrupt account).
        _validate_projection_exact_leaf_types(expected)
        if expected != projection:
            raise ValueError(
                "materialization projection is not derived from the bound account"
            )
        if wire_json is None:
            return None
        # Prove the admitted bytes belong to THIS verified projection —
        # publicly constructed carriers with arbitrary wire_json refuse
        # here — and return the ONE decoded value that hashing and
        # emission must consume (decoded through the captured primitive,
        # not a later-resolved module global).
        if type(wire_json) is not str:
            raise TypeError("wire_json must be an exact str")
        expected_json = encode_json(
            _witness_projection_wire(projection),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        if wire_json != expected_json:
            raise ValueError(
                "bound wire bytes are not the canonical serialization of the "
                "verified projection"
            )
        decoded: dict[str, Any] = decode_json(wire_json)
        return decoded

    def _bind(
        result: MaterializationResult | MaterializationAccount,
        *,
        statute_id: str,
        as_of: str,
        query_type: str,
        territory: Any,
        value_disposition: Literal[
            "substituted",
            "equal_no_substitution",
            "embedded_projection",
            "no_value",
            "withheld",
        ],
    ) -> BoundMaterializationIntegrity:
        """Bind the canonical account to the exact response selector and project.

        ``with_selector_context`` rejects certificate drift and revalidates
        certificate-absent temporary-expiry selector context, so the
        projection can never account for evidence belonging to a different
        query.
        """
        # Gate the carriers BEFORE selector-context validation: the
        # certificate/expiry comparisons inside with_selector_context would
        # otherwise delegate to a lying nested leaf.
        supplied = result if type(result) is MaterializationAccount else result.account
        if type(supplied) is not MaterializationAccount:
            raise TypeError("result account must be exactly MaterializationAccount")
        _validate_account_exact_carrier_types(supplied)
        account = supplied.with_selector_context(
            statute_id=statute_id,
            as_of=as_of,
            query_type=query_type,
            territory=str(territory) if territory is not None else None,
        )
        projection = derive(account, value_disposition=value_disposition)
        _verify(
            account,
            projection,
            statute_id=statute_id,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )
        witness_wire = _witness_projection_wire(projection)
        if projection.to_wire() != witness_wire:
            raise ValueError(
                "materialization projection wire serialization diverged from "
                "the closure-held witness codec"
            )
        wire_json = encode_json(
            witness_wire,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return BoundMaterializationIntegrity(
            account=account, projection=projection, wire_json=wire_json
        )

    return _verify, _bind


_verify_materialization_projection, _bound_materialization_integrity = (
    _build_materialization_binding()
)


@dataclass(frozen=True, slots=True)
class MaterializedPayloadProjection:
    """Typed outcome of the composite-ancestor materialized-read projection.

    ``integrity is None`` means no whole-statute materialization was attempted
    for this read; otherwise the bound projection is present on every path —
    equality, substitution, no-value, and withheld alike. ``version is None``
    with a CLEAN integrity means the authoritative materialized tree supplies
    no node at the selected address: the unreconciled timeline version is
    never served, and the caller emits the existing non-selected
    target-resolution outcome.
    """

    version: ProvisionVersion | None
    content_derivation: dict[str, Any] | None
    integrity: BoundMaterializationIntegrity | None


def _materialized_payload_version(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    base: IRStatute | None,
    address: LegalAddress,
    version: ProvisionVersion,
    as_of: str,
    query_type: Literal["governing", "in_force"],
    territory: Any,
    statute_id: str,
    admission_context: TimelineAbsenceAdmissionContext | None = None,
    required_effect_influence_account: TimelineRequiredEffectInfluenceAccount | None = None,
) -> MaterializedPayloadProjection:
    """Use PIT-materialized content for reads of composite ancestor provisions."""

    if base is None or version.content is None:
        return MaterializedPayloadProjection(version, None, None)
    if not any(candidate.has_prefix(address) and candidate != address for candidate in timelines):
        return MaterializedPayloadProjection(version, None, None)
    # Keep the full map. materialize_pit_ex rebuilds this composite from
    # ancestor timelines as well as the descendant overlays that triggered
    # the call; a descendant-only map would drop those ancestors.
    materialized_result = materialize_pit_ex(
        dict(timelines),
        as_of=as_of,
        base=base,
        query_type=query_type,
        territory=str(territory) if territory is not None else None,
        admission_context=admission_context,
        required_effect_influence_account=required_effect_influence_account,
    )
    bound_no_value = _bound_materialization_integrity(
        materialized_result,
        statute_id=statute_id,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
        value_disposition="no_value",
    )
    if bound_no_value.projection.blocking:
        # Degraded bound account: the derived projection already carries
        # value_disposition="withheld"; the caller withholds the value.
        return MaterializedPayloadProjection(version, None, bound_no_value)
    materialized_content = resolve_tree(materialized_result.statute.body, address.path)
    if materialized_content is None:
        # A clean bound account whose materialized tree lacks the selected
        # composite node is a state-specific no-value outcome, not a
        # materialization blocker: degradation is owned by core alone. The
        # authoritative materialized whole-statute state supplies no node at
        # this address, so NO version is served — the caller emits the
        # existing non-selected target-resolution outcome with the clean
        # projection carried.
        return MaterializedPayloadProjection(None, None, bound_no_value)
    if materialized_content.to_jsonable_dict() == version.content.to_jsonable_dict():
        return MaterializedPayloadProjection(
            version,
            None,
            _bound_materialization_integrity(
                materialized_result,
                statute_id=statute_id,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                value_disposition="equal_no_substitution",
            ),
        )

    selected_hash = _content_hash(version)
    materialized_hash = irnode_content_hash(materialized_content)
    contributor = _latest_materialized_contributor(
        timelines,
        address=address,
        as_of=as_of,
        query_type=query_type,
        territory=territory,
    )
    materialized_source = version.source
    contributor_address: LegalAddress | None = None
    if (
        contributor is not None
        and _version_rank(contributor[1]) > _version_rank(version)
        and contributor[1].source is not None
    ):
        contributor_address, contributor_version = contributor
        materialized_source = contributor_version.source
    materialized_version = replace(
        version,
        content=materialized_content,
        content_hash=materialized_hash,
        source=materialized_source,
    )
    derivation: dict[str, Any] = {
        "mode": "pit_materialized_descendant_overlays",
        "hash_role": "included_in_content_hash_and_derived_state_hash",
        "selected_version_content_hash": selected_hash,
        "materialized_content_hash": materialized_hash,
        "selected_version_effective": version.effective,
        "selected_version_enacted": version.enacted,
        "address": _address_wire(address),
    }
    if contributor_address is not None:
        derivation["metadata_source_address"] = _address_wire(contributor_address)
        derivation["metadata_source_statute"] = materialized_source.statute_id if materialized_source else None
        derivation["metadata_selection_basis"] = (
            "latest compatible selected descendant contributor; "
            "parent temporal identity retained"
        )
    return MaterializedPayloadProjection(
        materialized_version,
        derivation,
        _bound_materialization_integrity(
            materialized_result,
            statute_id=statute_id,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            value_disposition="substituted",
        ),
    )


_SELECTED_DIAGNOSTIC_CODES = frozenset(
    {
        "APPLY.UNCOVERED_BODY_RECOVERY",
        "APPLY.FALLBACK_WHOLE_SECTION_REPLACE",
        "ELAB.OMISSION_EXPANSION",
        "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED",
    }
)


def _selected_diagnostics(
    findings: tuple[Finding, ...],
    *,
    version: ProvisionVersion | None,
    address: LegalAddress,
) -> list[dict[str, Any]]:
    """Expose non-clean recovery evidence on otherwise servable answers."""

    if version is None or version.source is None or not findings:
        return []
    source_statute = version.source.statute_id
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for finding in findings:
        if finding.kind not in _SELECTED_DIAGNOSTIC_CODES:
            continue
        if finding.source_statute != source_statute:
            continue
        if not _finding_relevant_to_selected_address(finding, address):
            continue
        row = _selected_diagnostic_payload(finding)
        key = _selected_diagnostic_dedupe_key(row)
        if key in seen:
            continue
        seen.add(key)
        rows.append(row)
    return rows


def _selected_diagnostic_dedupe_key(row: Mapping[str, Any]) -> str:
    if row.get("code") == "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED":
        detail = row.get("detail")
        if isinstance(detail, Mapping):
            semantic_key = {
                "code": row.get("code"),
                "source_statute": row.get("source_statute"),
                "uncovered_count": detail.get("uncovered_count"),
                "total_units": detail.get("total_units"),
                "uncov_ratio": detail.get("uncov_ratio"),
                "coverage_confidence": detail.get("confidence"),
                "signals": detail.get("signals"),
            }
            return _sha256_canonical(semantic_key)
    return _sha256_canonical(row)


def _finding_relevant_to_selected_address(finding: Finding, address: LegalAddress) -> bool:
    """Return true when a recovery finding is source-wide or target-matched."""

    if finding.kind == "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED":
        # Coverage findings are source-wide: they explain that this amendment's
        # chapter-level recovery proceeded under degraded confidence.
        return True
    detail = finding.detail
    target_norm = detail.get("target_norm")
    if target_norm is None:
        return True
    section = _address_label(address, "section")
    if section != str(target_norm):
        return False
    target_chapter = detail.get("target_chapter")
    if target_chapter is not None and _address_label(address, "chapter") != str(target_chapter):
        return False
    target_part = detail.get("target_part")
    return not (target_part is not None and _address_label(address, "part") != str(target_part))


def _address_label(address: LegalAddress, kind: str) -> str | None:
    for part_kind, label in reversed(address.path):
        if part_kind == kind:
            return label
    return None


def _selected_diagnostic_payload(finding: Finding) -> dict[str, Any]:
    return {
        "code": finding.kind,
        "role": finding.role,
        "stage": finding.stage,
        "source_statute": finding.source_statute,
        "finding_blocking": finding.blocking,
        "seam_blocking": False,
        "detail": dict(finding.detail),
        "hash_role": "excluded_from_derived_state_hash",
    }


def _parse_addr(addr_str: str) -> LegalAddress | None:
    pairs: list[tuple[str, str]] = []
    for part in addr_str.split("/"):
        if ":" not in part:
            return None
        kind, label = part.split(":", 1)
        kind = kind.strip()
        label = label.strip()
        if not kind or not label:
            return None
        pairs.append((kind, label))
    if not pairs:
        return None
    return LegalAddress(path=tuple(pairs))


def _fi_section_suggestion(number: str, letter: str | None) -> str:
    suffix = str(letter or "").lower()
    return f"section:{number}{suffix}"


def _address_resolution_diagnostic(resolution: AddressResolution) -> dict[str, Any] | None:
    if resolution.resolution_status != "address_not_found" or not resolution.suggestions:
        return None
    return {
        "code": "LAWVM_PROVISION_ADDRESS_NOT_FOUND",
        "message": "requested provision was not found in the materialized replay timeline",
        "nearby_address_candidates": [
            _address_wire(candidate) for candidate in resolution.suggestions
        ],
        "suggestion_status": "non_authoritative_query_help_only",
    }


def _nearby_address_suggestions(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    target: LegalAddress,
    *,
    limit: int = 5,
) -> tuple[LegalAddress, ...]:
    target_section = _last_path_component(target, "section")
    if not target_section:
        return ()
    normalized_target = _fi_address_label_key(target_section)
    if not normalized_target:
        return ()
    same_normalized = tuple(
        address
        for address in sorted(timelines, key=str)
        if _fi_address_label_key(_last_path_component(address, "section")) == normalized_target
    )
    if same_normalized:
        return same_normalized[:limit]
    target_number = _leading_int(target_section)
    if target_number is None:
        return ()
    nearby = []
    for address in sorted(timelines, key=str):
        section_label = _last_path_component(address, "section")
        section_number = _leading_int(section_label)
        if section_number is None:
            continue
        distance = abs(section_number - target_number)
        if distance <= 3:
            nearby.append((distance, str(address), address))
    return tuple(address for _distance, _text, address in sorted(nearby)[:limit])


def _last_path_component(address: LegalAddress, kind: str) -> str:
    for component_kind, label in reversed(address.path):
        if component_kind == kind:
            return label
    return ""


def _fi_address_label_key(label: str) -> str:
    return re.sub(r"[\s§]+", "", str(label or "")).lower()


def _leading_int(value: str) -> int | None:
    match = re.match(r"\s*(\d+)", str(value or ""))
    if match is None:
        return None
    return int(match.group(1))


def _query_payload(
    *,
    statute_id: str,
    provision: str,
    as_of: str,
    query_type: str,
    territory: str | None,
) -> dict[str, Any]:
    return {
        "statute_id": statute_id,
        "provision": provision,
        "as_of": as_of,
        "query_type": query_type,
        "territory": territory,
    }


def _address_wire(address: LegalAddress, *, include_identity: bool = False) -> dict[str, Any]:
    wire = legal_address_wire(address)
    if wire is None:
        raise AssertionError("resolved address lost its legal address projection")
    if not include_identity:
        wire.pop("root", None)
        wire.pop("ordinals", None)
    return {**wire, "special": wire.get("special"), "text": str(address)}


def _selection_payload(
    selection: VersionSelectionResult, *, include_identity: bool,
) -> dict[str, Any]:
    certificate = selection.certificate
    cert_payload = None
    if certificate is not None:
        cert_payload = {
            "address": _address_wire(certificate.address, include_identity=include_identity),
            "as_of": certificate.as_of,
            "query_type": certificate.query_type,
            "territory": certificate.territory,
            "selected_rail": certificate.selected_rail,
            "candidate_count": certificate.candidate_count,
            "selected_effective": certificate.selected_effective,
            "selected_enacted": certificate.selected_enacted,
            "required_dimensions": list(certificate.required_dimensions),
        }
    return {
        "selection_status": selection.selection_status,
        "required_dimensions": list(selection.required_dimensions),
        "certificate": cert_payload,
    }


def _lineage_payload(
    *,
    jurisdiction: str,
    statute_id: str,
    address: LegalAddress | None,
    migration_events: tuple[MigrationEvent, ...],
    as_of: str,
) -> dict[str, Any]:
    if address is None:
        payload = {
            "lineage_status": "unresolved_address",
            "address_chain": [],
            "migration_event_count_considered": len(migration_events),
        }
        return _lineage_payload_with_fingerprint(
            payload,
            jurisdiction=jurisdiction,
            statute_id=statute_id,
        )
    chain = lineage_address_chain(
        address,
        migration_events,
        as_of_date=as_of,
        address_prefix_matches=lambda current, prefix: current.has_prefix(prefix),
    )
    status = "migration_chain" if len(chain) > 1 else "self_only"
    payload = {
        "lineage_status": status,
        "address_chain": [_address_wire(chain_address) for chain_address in chain],
        "migration_event_count_considered": len(migration_events),
    }
    return _lineage_payload_with_fingerprint(
        payload,
        jurisdiction=jurisdiction,
        statute_id=statute_id,
    )


def _lineage_payload_with_fingerprint(
    lineage: Mapping[str, Any],
    *,
    jurisdiction: str,
    statute_id: str,
) -> dict[str, Any]:
    payload = dict(lineage)
    fingerprint_input = {
        "schema": "lawvm.provision_state.lineage.v1",
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "lineage": _lineage_hash_input(lineage),
    }
    payload["fingerprint"] = _sha256_canonical(fingerprint_input)
    payload["fingerprint_algorithm"] = "sha256"
    payload["fingerprint_semantics"] = (
        "sha256(canonical lawvm.provision_state.lineage.v1: jurisdiction, "
        "statute_id, status, address_chain, migration_event_count_considered); "
        "excluded from derived_state_hash"
    )
    return payload


def _lineage_hash_input(lineage: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if lineage is None:
        return None
    return {
        "lineage_status": lineage.get("lineage_status"),
        "address_chain": lineage.get("address_chain", []),
        "migration_event_count_considered": lineage.get("migration_event_count_considered", 0),
    }


def _expiry_block(
    overlay: FixedTermSeamOverlay | None,
    statute_id: str,
    address: LegalAddress,
) -> dict[str, Any] | None:
    """Build the seam ``expiry`` provenance/diagnostic block, or None."""
    if overlay is None:
        return None
    if overlay.disposition is ValidityDisposition.EXPIRED:
        bound = overlay.bound
        block: dict[str, Any] = {
            "kind": "fixed_term_statute",
            "scope": "whole_statute",
            "source_statute": statute_id,
            "valid_until": overlay.valid_until,
            "expires_on": overlay.expires_on,
        }
        if bound is not None:
            block["source_provision"] = str(bound.source_provision)
            block["source_version_effective"] = bound.effective
            block["source"] = bound.source_version_id
            block["source_text"] = bound.source_text
            block["source_hash"] = bound.source_hash
            block["rule_id"] = bound.rule_id
            # Finland's checked account owns an intrinsic row identity.  Do
            # not project the legacy ``source_version@effective`` token, which
            # collides when two source rows share those fields; the UK lane
            # remains on its existing narrow owner until its own account cutover.
            block["governing_bound_id"] = (
                overlay.validity_account.governing_row_id()
                if overlay.validity_account is not None
                else bound.bound_id()
            )
            if bound.bound_kind != "stated_expiry":
                # Non-default bound kinds (toistaiseksi outer cap, computed
                # duration): status is still expired past the bound (no weaker
                # "possibly expired"), but the consumer can see what kind of
                # bound it is and whether earlier termination was possible.
                block["bound_kind"] = bound.bound_kind
                block["source_phrase_kind"] = bound.source_phrase_kind
                block["earlier_termination_possible"] = (
                    bound.earlier_termination_possible
                )
            if bound.epistemic_status != "grammar_fact":
                # Computed/inferred ends must never read as grammar facts.
                block["epistemic_status"] = bound.epistemic_status
            if bound.arithmetic_authority:
                # Duration arithmetic provenance: the named authority, its
                # recorded scope caveat (150/1930 §1 governs procedural
                # deadlines; applying it to whole-law validity is a recorded
                # inference), and the inputs the end was computed from.
                block["arithmetic_authority"] = bound.arithmetic_authority
                block["authority_scope_caveat"] = bound.authority_scope_caveat
                block["duration_spec"] = bound.duration_spec
            if bound.commencement_date:
                block["commencement_date"] = bound.commencement_date
                block["commencement_source_kind"] = bound.commencement_source_kind
        if overlay.late_extension_gap:
            block["diagnostic"] = "TEMPORAL.FIXED_TERM_LATE_EXTENSION_GAP"
        return block
    # Blocked (unparseable / ambiguous): expose the blocking diagnostic so the
    # consumer never reads the answer as confirmed-in-force.
    return {
        "kind": "fixed_term_statute_unverified",
        "scope": "whole_statute",
        "source_statute": statute_id,
        "diagnostic": overlay.diagnostic_code,
        "blocking": True,
    }


def _version_payload(
    version: ProvisionVersion | None,
    *,
    content_state_override: str | None = None,
) -> dict[str, Any] | None:
    if version is None:
        return None
    content_state = content_state_override or (
        "tombstone"
        if version.content is None or content_is_repeal_placeholder(version.content)
        else "live"
    )
    return {
        "effective": version.effective,
        "enacted": version.enacted,
        "expires": version.expires,
        "variant_kind": version.variant_kind,
        "content_state": content_state,
        "applicability": [
            {
                "dimension": predicate.dimension,
                "includes": sorted(predicate.includes),
            }
            for predicate in version.applicability
        ],
    }


def _content_hash(version: ProvisionVersion | None) -> str:
    if version is None:
        return ""
    if content_is_repeal_placeholder(version.content):
        return ""
    if version.content_hash:
        return version.content_hash
    return irnode_content_hash(version.content)


def _structured_content_hash(version: ProvisionVersion | None) -> str:
    if version is None or version.content is None or content_is_repeal_placeholder(version.content):
        return ""
    return _sha256_canonical(version.content.to_jsonable_dict())


def _hash_payload(
    *,
    payload_status: str,
    statute_id: str,
    jurisdiction: str,
    query: Mapping[str, Any],
    address: LegalAddress | None,
    lineage: Mapping[str, Any] | None,
    version: ProvisionVersion | None,
    content_hash: str,
    expiry: Mapping[str, Any] | None = None,
    content_state_override: str | None = None,
    timeline_broken_at: Mapping[str, Any] | None = None,
    timeline_integrity: Mapping[str, Any] | None = None,
    materialization_integrity: Mapping[str, Any] | None = None,
    include_address_identity: bool = False,
) -> dict[str, str]:
    structured_content_hash = _structured_content_hash(version)
    derived_input = {
        "schema": SCHEMA,
        "provision_status": payload_status,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "query": query,
        "resolved_address": (
            _address_wire(address, include_identity=include_address_identity) if address is not None else None
        ),
        "lineage": _lineage_hash_input(lineage),
        "version": _version_payload(version, content_state_override=content_state_override),
        "content_hash": content_hash,
    }
    # Only mutate the hashed state when the fixed-term overlay is active, so the
    # flag-OFF default path remains byte-identical.
    if expiry is not None:
        derived_input["expiry"] = expiry
    # Same conditional-member discipline for timeline-integrity surfacing:
    # responses without break evidence hash byte-identically.
    if timeline_integrity is not None:
        derived_input["timeline_broken_at"] = timeline_broken_at
        derived_input["timeline_integrity"] = timeline_integrity
    # The materialization-integrity projection is legal-state identity on
    # EVERY attempted whole-statute materialization, clean or blocking; only
    # responses that never attempt one hash byte-identically to 0.3.
    if materialization_integrity is not None:
        derived_input["materialization_integrity"] = materialization_integrity
    return {
        "content_hash": content_hash,
        "content_hash_semantics": "sha256(irnode_to_text(content)); text-only; empty for absent/tombstone",
        "structured_content_hash": structured_content_hash,
        "structured_content_hash_semantics": (
            "sha256(canonical IRNode.to_jsonable_dict(content)); structure+attrs+labels+text; "
            "empty for absent/tombstone; excluded from derived_state_hash"
        ),
        "derived_state_hash": _sha256_canonical(derived_input),
        "derived_state_hash_semantics": (
            "sha256(canonical lawvm.provision_state.v1 state: status, query, "
            "resolved address, lineage control fields, version temporal metadata, "
            "applicability, content_hash; plus, when present, the conditional "
            "expiry, timeline-integrity, and materialization-integrity "
            "projection control members)"
        ),
    }


def _text_payload(version: ProvisionVersion | None) -> dict[str, Any]:
    if version is None or version.content is None or content_is_repeal_placeholder(version.content):
        return {
            "rendered": "",
            "available": False,
        }
    return {
        "rendered": irnode_to_text(version.content),
        "available": True,
    }


def _ir_payload(version: ProvisionVersion | None) -> dict[str, Any] | None:
    if version is None or version.content is None or content_is_repeal_placeholder(version.content):
        return None
    return version.content.to_jsonable_dict()


def _source_payload(version: ProvisionVersion | None) -> dict[str, str] | None:
    if version is None or version.source is None:
        return None
    source = version.source
    return {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "commencement_source": source.commencement_source,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
    }


def _source_locator_payload(
    *,
    statute_id: str,
    jurisdiction: str,
    address: LegalAddress,
    version: ProvisionVersion | None,
    source_xml_provider: Callable[[str], bytes | None] | None = None,
    committed_source_locator_provider: CommittedSourceLocatorProvider | None = None,
) -> dict[str, Any] | None:
    if jurisdiction != "fi":
        return None
    if (
        version is not None
        and type(version.replay_origin) is CommittedContributionWriteOrigin
        and (version.source is None or not version.source.statute_id)
    ):
        if committed_source_locator_provider is None:
            return None
        locator = committed_source_locator_provider(address, version)
        return locator.to_dict() if locator is not None else None
    from lawvm.finland.statute_id import engine_statute_id

    source_sid = statute_id
    artifact_kind = "base_statute_xml"
    locator_status = "base_statute_locator"
    source_quote = _source_quote_payload(version)
    if version is not None and version.source is not None and version.source.statute_id:
        source_sid = version.source.statute_id
        artifact_kind = "operation_source_statute_xml"
        locator_status = "operation_source_locator"
    # The response keeps the caller's work ID. The locator names the member
    # in the Finlex archive, which uses the same year/number key as the bytes.
    source_sid = engine_statute_id(source_sid)
    document_uri = statute_url(source_sid)
    target_xpath = _finlex_target_xpath_candidate(address)
    source_xpath = target_xpath if artifact_kind == "base_statute_xml" else ""
    xpath_status = (
        "finlex_structural_xpath_candidate"
        if source_xpath
        else "unavailable_operation_source_target_not_xml_anchored"
        if artifact_kind == "operation_source_statute_xml"
        else "unavailable_initial_surface"
    )
    detail: dict[str, Any] = {
        "locator_status": locator_status,
        "document_locator_status": "canonical_finlex_document_uri",
        "selected_target_address": str(address),
        "precision": "document_plus_resolved_target_legal_address",
        "target_legal_address_kind": "lawvm_resolved_target",
        "target_address_authority": "resolved_replay_timeline_address",
        "target_xpath_candidate": target_xpath or "unavailable",
        "target_xpath_candidate_status": (
            "finlex_structural_xpath_candidate" if target_xpath else "unavailable_unsupported_address_kind"
        ),
        "xpath": source_xpath or "unavailable",
        "xpath_status": xpath_status,
        "byte_span": "unavailable",
        "byte_span_status": "unavailable_initial_surface",
        "hash_role": "excluded_from_derived_state_hash",
    }
    span = None
    source_xml_bytes = None
    if source_xml_provider is not None and (
        (artifact_kind == "base_statute_xml" and source_xpath)
        or (artifact_kind == "operation_source_statute_xml" and source_quote is not None)
    ):
        source_xml_bytes = source_xml_provider(source_sid)
    artifact_digest = ""
    artifact_digest_algorithm = ""
    if source_xml_bytes is not None:
        artifact_digest = hashlib.sha256(source_xml_bytes).hexdigest()
        artifact_digest_algorithm = "sha256"
        detail["artifact_digest"] = artifact_digest
        detail["artifact_digest_algorithm"] = artifact_digest_algorithm
        detail["artifact_digest_status"] = "source_xml_bytes_sha256"
    else:
        detail["artifact_digest_status"] = "unavailable_source_xml_not_loaded"
    if artifact_kind == "base_statute_xml" and source_xpath and source_xml_provider is not None:
        span = _finlex_source_xml_element_span(
            source_xml_bytes,
            xpath=source_xpath,
            fallback_eid=_finlex_eid_candidate(address),
        )
        detail.update(span["detail"])
    elif (
        artifact_kind == "operation_source_statute_xml"
        and source_quote is not None
        and version is not None
        and version.source is not None
        and source_xml_provider is not None
    ):
        span = _operation_source_xml_quote_span(
            source_xml_bytes,
            raw_source_text=version.source.raw_text,
        )
        detail.update(span["detail"])
    if source_quote is not None:
        if span is not None and span.get("source_witness_detail"):
            source_quote.update(span["source_witness_detail"])
        source_quote = _operation_source_witness_payload(
            source_quote,
            artifact_id=source_sid,
            locator=document_uri,
            artifact_digest=artifact_digest,
            artifact_digest_algorithm=artifact_digest_algorithm,
        )
        detail["source_witness"] = source_quote
        detail["source_witness_status"] = "operation_source_raw_text_available"
    else:
        detail["source_witness_status"] = "unavailable_no_operation_source_raw_text"
    locator = SourceLocator(
        jurisdiction=jurisdiction,
        artifact_kind=artifact_kind,
        source_id=f"finlex:{artifact_kind}:{source_sid}",
        document_uri=document_uri,
        structural_path=f"lawvm-target:{address}",
        xpath=source_xpath,
        char_span=span["char_span"] if span is not None else None,
        byte_span=span["byte_span"] if span is not None else None,
        artifact_digest=artifact_digest,
        artifact_digest_algorithm=artifact_digest_algorithm,
        quote_hash=source_quote["quote_hash"] if source_quote is not None else "",
        statute_id=source_sid,
        normalization_policy="finlex_statute_document_locator.v1",
        detail=detail,
    )
    return locator.to_dict()


_FINLEX_ADDRESS_KIND_TO_XML_TAG = {
    "part": "part",
    "chapter": "chapter",
    "section": "section",
    "subsection": "subsection",
    "paragraph": "paragraph",
    "subparagraph": "subparagraph",
    "item": "item",
}
_FINLEX_XPATH_TRANSLATE_FROM = "ABCDEFGHIJKLMNOPQRSTUVWXYZÅÄÖ §)."
_FINLEX_XPATH_TRANSLATE_TO = "abcdefghijklmnopqrstuvwxyzåäö"


def _finlex_target_xpath_candidate(address: LegalAddress) -> str:
    """Return a deterministic Finlex AKN XPath candidate for a LawVM address.

    This is intentionally a candidate locator, not a byte-span proof. Finland
    replay timelines carry stable ``LegalAddress`` objects, but provision-state
    does not yet retain the original lxml element pointer. The XPath mirrors the
    same <num> normalization used by Finnish XML ingestion and falls back to
    ordinal matching for generated positional subsection/paragraph labels.
    """
    parts: list[str] = ["//*[local-name()='body']"]
    for kind, label in address.path:
        tag = _FINLEX_ADDRESS_KIND_TO_XML_TAG.get(kind)
        if tag is None:
            return ""
        parts.append(f"/*[local-name()={_xpath_literal(tag)}][{_finlex_num_predicate(kind, tag, label)}]")
    return "".join(parts)


def _finlex_source_xml_element_span(
    xml_bytes: bytes | None,
    *,
    xpath: str,
    fallback_eid: str = "",
) -> dict[str, Any]:
    if not xml_bytes:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_source_xml_not_loaded",
            },
        }
    from lxml import etree

    try:
        text = xml_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_source_xml_not_utf8",
            },
        }
    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_source_xml_parse_failed",
            },
        }
    matches = root.xpath(xpath)
    match_basis = "xpath_candidate"
    xpath_match_count = len(matches) if isinstance(matches, list) else 0
    if (not isinstance(matches, list) or len(matches) != 1) and fallback_eid:
        matches = root.xpath(f"//*[@eId={_xpath_literal(fallback_eid)}]")
        match_basis = "fallback_eid"
    if not isinstance(matches, list) or len(matches) != 1:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_xpath_match_count_not_one",
                "source_xml_xpath_match_count": xpath_match_count,
                "source_xml_fallback_eid": fallback_eid,
                "source_xml_fallback_match_count": len(matches) if isinstance(matches, list) else 0,
            },
        }
    element = matches[0]
    if not isinstance(element, etree._Element):
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_xpath_match_not_element",
            },
        }
    eid = str(element.get("eId") or "")
    if not eid:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_xpath_match_missing_eid",
            },
        }
    tag = etree.QName(element).localname
    char_span = _raw_xml_eid_element_char_span(text, local_tag=tag, eid=eid)
    if char_span is None:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "source_xml_span_status": "unavailable_raw_xml_eid_scan_failed",
                "source_xml_eid": eid,
                "source_xml_local_tag": tag,
            },
        }
    byte_span = (
        len(text[: char_span[0]].encode("utf-8")),
        len(text[: char_span[1]].encode("utf-8")),
    )
    return {
        "char_span": char_span,
        "byte_span": byte_span,
        "detail": {
            "char_span": list(char_span),
            "char_span_status": "finlex_raw_xml_eid_element_scan",
            "char_span_basis": _finlex_span_basis(match_basis),
            "byte_span": list(byte_span),
            "byte_span_status": "finlex_raw_xml_eid_element_scan_utf8",
            "byte_span_basis": "UTF-8 byte offsets derived from exact raw XML character span.",
            "source_xml_span_status": "available",
            "source_xml_span_match_basis": match_basis,
            "source_xml_xpath_match_count": xpath_match_count,
            "source_xml_eid": eid,
            "source_xml_local_tag": tag,
        },
    }


def _operation_source_xml_quote_span(
    xml_bytes: bytes | None,
    *,
    raw_source_text: str,
) -> dict[str, Any]:
    raw_text = str(raw_source_text or "").strip()
    if not raw_text:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "operation_source_xml_span_status": "unavailable_empty_operation_source_raw_text",
            },
            "source_witness_detail": {
                "artifact_span_status": "unavailable_empty_operation_source_raw_text",
            },
        }
    if not xml_bytes:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "operation_source_xml_span_status": "unavailable_source_xml_not_loaded",
            },
            "source_witness_detail": {
                "artifact_span_status": "unavailable_source_xml_not_loaded",
            },
        }
    try:
        text = xml_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "operation_source_xml_span_status": "unavailable_source_xml_not_utf8",
            },
            "source_witness_detail": {
                "artifact_span_status": "unavailable_source_xml_not_utf8",
            },
        }
    match_count = text.count(raw_text)
    first = text.find(raw_text)
    if match_count == 0:
        container_span = _operation_source_xml_text_container_span(
            xml_bytes,
            raw_xml_text=text,
            raw_source_text=raw_text,
        )
        if container_span is not None:
            return container_span
        sequence_span = _operation_source_xml_text_sequence_span(
            xml_bytes,
            raw_xml_text=text,
            raw_source_text=raw_text,
        )
        if sequence_span is not None:
            return sequence_span
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "operation_source_xml_span_status": "unavailable_operation_source_quote_not_found",
                "operation_source_xml_quote_match_count": 0,
            },
            "source_witness_detail": {
                "artifact_span_status": "unavailable_operation_source_quote_not_found",
                "artifact_span_match_count": 0,
            },
        }
    if match_count != 1:
        return {
            "char_span": None,
            "byte_span": None,
            "detail": {
                "operation_source_xml_span_status": "unavailable_operation_source_quote_not_unique",
                "operation_source_xml_quote_match_count": match_count,
            },
            "source_witness_detail": {
                "artifact_span_status": "unavailable_operation_source_quote_not_unique",
                "artifact_span_match_count": match_count,
            },
        }
    char_span = (first, first + len(raw_text))
    byte_span = (
        len(text[: char_span[0]].encode("utf-8")),
        len(text[: char_span[1]].encode("utf-8")),
    )
    detail = {
        "char_span": list(char_span),
        "char_span_status": "operation_source_raw_xml_quote_scan",
        "char_span_basis": (
            "Raw Finlex operation-source XML decoded as UTF-8; trimmed "
            "OperationSource.raw_text matched exactly once."
        ),
        "byte_span": list(byte_span),
        "byte_span_status": "operation_source_raw_xml_quote_scan_utf8",
        "byte_span_basis": "UTF-8 byte offsets derived from exact raw XML quote character span.",
        "operation_source_xml_span_status": "available",
        "operation_source_xml_quote_match_count": 1,
    }
    return {
        "char_span": char_span,
        "byte_span": byte_span,
        "detail": detail,
        "source_witness_detail": {
            "artifact_char_span": list(char_span),
            "artifact_byte_span": list(byte_span),
            "artifact_span_status": "operation_source_raw_xml_quote_scan",
            "artifact_span_basis": detail["char_span_basis"],
            "artifact_span_match_count": 1,
        },
    }


def _operation_source_xml_text_sequence_span(
    xml_bytes: bytes,
    *,
    raw_xml_text: str,
    raw_source_text: str,
) -> dict[str, Any] | None:
    """Anchor a condensed operation quote to a unique XML text-sequence container.

    Finland preambles sometimes split one operation source across sibling
    ``blockContainer`` elements and insert an ``*-originals`` qualification block
    between the executable action blocks. ``OperationSource.raw_text`` may carry
    the executable action sequence without that intervening qualification. This
    fallback therefore checks ordered token containment, not substring
    containment, and returns a containing-element span only when the match is
    unique.
    """
    from lxml import etree

    quote_tokens = _xml_text_sequence_tokens(raw_source_text)
    if len(quote_tokens) < 8:
        return None
    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return _unavailable_operation_source_container_span(
            "unavailable_operation_source_xml_parse_failed",
            match_count=0,
        )
    candidates: list[Any] = []
    for element in root.iter():
        if not isinstance(element, etree._Element):
            continue
        candidate_tokens = _xml_text_sequence_tokens(" ".join(str(part) for part in element.itertext()))
        if _contains_ordered_token_sequence(candidate_tokens, quote_tokens):
            candidates.append(element)
    if not candidates:
        return None
    smallest = [
        element
        for element in candidates
        if not any(other is not element and _xml_element_is_ancestor(element, other) for other in candidates)
    ]
    if len(smallest) != 1:
        return _unavailable_operation_source_container_span(
            "unavailable_operation_source_text_sequence_container_not_unique",
            match_count=len(smallest),
            candidate_count=len(candidates),
        )
    element = smallest[0]
    tag = etree.QName(element).localname
    eid = str(element.get("eId") or "")
    if eid:
        char_span = _raw_xml_eid_element_char_span(raw_xml_text, local_tag=tag, eid=eid)
        span_basis_detail = "eid"
    else:
        char_span = _raw_xml_sourceline_element_char_span(
            raw_xml_text,
            local_tag=tag,
            sourceline=int(getattr(element, "sourceline", 0) or 0),
            attrs=_raw_xml_stable_attrs(element),
        )
        span_basis_detail = "source_line_and_stable_attrs"
    if char_span is None:
        return _unavailable_operation_source_container_span(
            "unavailable_operation_source_text_sequence_container_raw_xml_scan_failed",
            match_count=1,
            candidate_count=len(candidates),
            eid=eid,
            local_tag=tag,
            sourceline=int(getattr(element, "sourceline", 0) or 0),
        )
    byte_span = (
        len(raw_xml_text[: char_span[0]].encode("utf-8")),
        len(raw_xml_text[: char_span[1]].encode("utf-8")),
    )
    span_status = "operation_source_raw_xml_text_sequence_container_scan"
    basis = (
        "Raw Finlex operation-source XML decoded as UTF-8; exact raw quote and "
        "contiguous normalized text-container quote did not occur, but the "
        "OperationSource.raw_text tokens appeared in order within exactly one "
        "smallest XML element. Span covers that containing XML element and may "
        "include intervening source qualification text; it does not cover exact "
        "quote bytes."
    )
    detail = {
        "char_span": list(char_span),
        "char_span_status": span_status,
        "char_span_basis": basis,
        "byte_span": list(byte_span),
        "byte_span_status": f"{span_status}_utf8",
        "byte_span_basis": "UTF-8 byte offsets derived from raw XML containing-element character span.",
        "operation_source_xml_span_status": "available",
        "operation_source_xml_quote_match_count": 0,
        "operation_source_xml_text_sequence_match_count": 1,
        "operation_source_xml_text_sequence_candidate_count": len(candidates),
        "operation_source_xml_text_sequence_token_count": len(quote_tokens),
        "operation_source_xml_text_sequence_local_tag": tag,
        "operation_source_xml_text_sequence_span_basis": span_basis_detail,
    }
    if eid:
        detail["operation_source_xml_text_sequence_eid"] = eid
    return {
        "char_span": char_span,
        "byte_span": byte_span,
        "detail": detail,
        "source_witness_detail": {
            "artifact_char_span": list(char_span),
            "artifact_byte_span": list(byte_span),
            "artifact_span_status": span_status,
            "artifact_span_basis": basis,
            "artifact_span_match_count": 1,
        },
    }


def _xml_text_sequence_tokens(value: str) -> list[str]:
    text = _normalize_xml_text_for_span_match(value)
    tokens: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "§":
            tokens.append(char)
            index += 1
            continue
        if not _xml_text_sequence_word_char(char):
            index += 1
            continue
        start = index
        index += 1
        while index < len(text) and _xml_text_sequence_word_char(text[index]):
            index += 1
        while (
            index + 1 < len(text)
            and text[index] == "/"
            and _xml_text_sequence_word_char(text[index + 1])
        ):
            index += 2
            while index < len(text) and _xml_text_sequence_word_char(text[index]):
                index += 1
        tokens.append(text[start:index].casefold())
    return tokens


def _xml_text_sequence_word_char(char: str) -> bool:
    return char == "_" or char.isalnum()


def _contains_ordered_token_sequence(candidate_tokens: list[str], quote_tokens: list[str]) -> bool:
    if not quote_tokens or len(candidate_tokens) < len(quote_tokens):
        return False
    offset = 0
    for token in quote_tokens:
        while offset < len(candidate_tokens) and candidate_tokens[offset] != token:
            offset += 1
        if offset == len(candidate_tokens):
            return False
        offset += 1
    return True


def _operation_source_xml_text_container_span(
    xml_bytes: bytes,
    *,
    raw_xml_text: str,
    raw_source_text: str,
) -> dict[str, Any] | None:
    """Anchor an operation quote to the smallest unique XML text container.

    Finlex operation-source raw text is extracted from rendered XML text, so the
    exact quote can cross inline markup boundaries. This fallback is deliberately
    coarser than ``operation_source_raw_xml_quote_scan``: the span covers the
    containing XML element, not exact quote bytes.
    """
    from lxml import etree

    normalized_quote = _normalize_xml_text_for_span_match(raw_source_text)
    if not normalized_quote:
        return None
    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return _unavailable_operation_source_container_span(
            "unavailable_operation_source_xml_parse_failed",
            match_count=0,
        )
    candidates: list[Any] = []
    for element in root.iter():
        if not isinstance(element, etree._Element):
            continue
        normalized_text = _normalize_xml_text_for_span_match(
            "".join(str(part) for part in element.itertext())
        )
        if normalized_quote in normalized_text:
            candidates.append(element)
    if not candidates:
        return None
    smallest = [
        element
        for element in candidates
        if not any(other is not element and _xml_element_is_ancestor(element, other) for other in candidates)
    ]
    if len(smallest) != 1:
        return _unavailable_operation_source_container_span(
            "unavailable_operation_source_text_container_not_unique",
            match_count=len(smallest),
            candidate_count=len(candidates),
        )
    smallest_element = smallest[0]
    element = smallest_element
    ancestor_steps = 0
    while element is not None and not str(element.get("eId") or ""):
        element = element.getparent()
        ancestor_steps += 1
    if element is None:
        smallest_tag = etree.QName(smallest_element).localname
        sourceline = int(getattr(smallest_element, "sourceline", 0) or 0)
        char_span = _raw_xml_sourceline_element_char_span(
            raw_xml_text,
            local_tag=smallest_tag,
            sourceline=sourceline,
            attrs=_raw_xml_stable_attrs(smallest_element),
        )
        eid = ""
        tag = smallest_tag
        span_status = "operation_source_raw_xml_text_container_sourceline_scan"
        span_basis_detail = "source_line_and_stable_attrs"
        if char_span is None:
            return _unavailable_operation_source_container_span(
                "unavailable_operation_source_text_container_missing_eid",
                match_count=1,
                candidate_count=len(candidates),
                local_tag=smallest_tag,
                sourceline=sourceline,
            )
    else:
        eid = str(element.get("eId") or "")
        tag = etree.QName(element).localname
        char_span = _raw_xml_eid_element_char_span(raw_xml_text, local_tag=tag, eid=eid)
        span_status = "operation_source_raw_xml_text_container_scan"
        span_basis_detail = "eid_or_nearest_eid_ancestor"
        if char_span is None:
            return _unavailable_operation_source_container_span(
                "unavailable_operation_source_text_container_raw_xml_scan_failed",
                match_count=1,
                candidate_count=len(candidates),
                eid=eid,
                local_tag=tag,
            )
    byte_span = (
        len(raw_xml_text[: char_span[0]].encode("utf-8")),
        len(raw_xml_text[: char_span[1]].encode("utf-8")),
    )
    basis = (
        "Raw Finlex operation-source XML decoded as UTF-8; exact raw quote did "
        "not occur, but normalized OperationSource.raw_text was contained in "
        "exactly one smallest XML element text surface. Span covers that "
        "containing XML element, or its nearest eId ancestor when the text "
        "container itself has no eId; when no eId ancestor exists, the span is "
        "balanced from the element source line and stable raw XML attributes. "
        "It does not cover exact quote bytes."
    )
    detail = {
        "char_span": list(char_span),
        "char_span_status": span_status,
        "char_span_basis": basis,
        "byte_span": list(byte_span),
        "byte_span_status": f"{span_status}_utf8",
        "byte_span_basis": "UTF-8 byte offsets derived from raw XML containing-element character span.",
        "operation_source_xml_span_status": "available",
        "operation_source_xml_quote_match_count": 0,
        "operation_source_xml_text_container_match_count": 1,
        "operation_source_xml_text_container_candidate_count": len(candidates),
        "operation_source_xml_text_container_local_tag": tag,
        "operation_source_xml_text_container_ancestor_steps": ancestor_steps,
        "operation_source_xml_text_container_span_basis": span_basis_detail,
    }
    if eid:
        detail["operation_source_xml_text_container_eid"] = eid
    return {
        "char_span": char_span,
        "byte_span": byte_span,
        "detail": detail,
        "source_witness_detail": {
            "artifact_char_span": list(char_span),
            "artifact_byte_span": list(byte_span),
            "artifact_span_status": span_status,
            "artifact_span_basis": basis,
            "artifact_span_match_count": 1,
        },
    }


def _normalize_xml_text_for_span_match(value: str) -> str:
    return " ".join(str(value or "").split())


def _xml_element_is_ancestor(candidate_ancestor: Any, candidate_child: Any) -> bool:
    parent = candidate_child.getparent()
    while parent is not None:
        if parent is candidate_ancestor:
            return True
        parent = parent.getparent()
    return False


def _unavailable_operation_source_container_span(
    span_status: str,
    *,
    match_count: int,
    candidate_count: int = 0,
    eid: str = "",
    local_tag: str = "",
    sourceline: int = 0,
) -> dict[str, Any]:
    counter_family = "text_sequence" if "text_sequence" in span_status else "text_container"
    detail: dict[str, Any] = {
        "operation_source_xml_span_status": span_status,
        "operation_source_xml_quote_match_count": 0,
        f"operation_source_xml_{counter_family}_match_count": match_count,
        f"operation_source_xml_{counter_family}_candidate_count": candidate_count,
    }
    if eid:
        detail[f"operation_source_xml_{counter_family}_eid"] = eid
    if local_tag:
        detail[f"operation_source_xml_{counter_family}_local_tag"] = local_tag
    if sourceline:
        detail[f"operation_source_xml_{counter_family}_sourceline"] = sourceline
    return {
        "char_span": None,
        "byte_span": None,
        "detail": detail,
        "source_witness_detail": {
            "artifact_span_status": span_status,
            "artifact_span_match_count": match_count,
        },
    }


def _finlex_span_basis(match_basis: str) -> str:
    if match_basis == "xpath_candidate":
        return (
            "Raw Finlex source XML decoded as UTF-8; XPath candidate matched "
            "one element with eId; raw scan balanced the matching element tag."
        )
    return (
        "Raw Finlex source XML decoded as UTF-8; XPath candidate did not "
        "match exactly one element; fallback eId matched one element; raw "
        "scan balanced the matching element tag."
    )


def _finlex_eid_candidate(address: LegalAddress) -> str:
    segments: list[str] = []
    for kind, label in address.path:
        prefix = _FINLEX_EID_SEGMENT_PREFIX.get(kind)
        if not prefix:
            return ""
        segments.append(f"{prefix}_{label}")
    return "__".join(segments)


_FINLEX_EID_SEGMENT_PREFIX = {
    "part": "part",
    "chapter": "chp",
    "section": "sec",
    "subsection": "subsec",
    "paragraph": "para",
    "subparagraph": "subpara",
    "item": "item",
}


def _raw_xml_eid_element_char_span(
    text: str,
    *,
    local_tag: str,
    eid: str,
) -> tuple[int, int] | None:
    start = _raw_xml_eid_start(text, local_tag=local_tag, eid=eid)
    if start is None:
        return None
    return _raw_xml_local_tag_element_char_span_from_start(text, local_tag=local_tag, start=start)


def _raw_xml_local_tag_element_char_span_from_start(
    text: str,
    *,
    local_tag: str,
    start: int,
) -> tuple[int, int] | None:
    tag_re = _raw_xml_local_tag_re(local_tag)
    depth = 0
    for match in tag_re.finditer(text, start):
        token = match.group(0)
        closing = token.startswith("</")
        self_closing = token.rstrip().endswith("/>")
        if closing:
            depth -= 1
            if depth == 0:
                return (start, match.end())
        elif not self_closing:
            depth += 1
        elif match.start() == start:
            return (start, match.end())
    return None


def _raw_xml_sourceline_element_char_span(
    text: str,
    *,
    local_tag: str,
    sourceline: int,
    attrs: Mapping[str, str],
) -> tuple[int, int] | None:
    if sourceline <= 0:
        return None
    line_start = _line_start_offset(text, sourceline)
    if line_start is None:
        return None
    line_end = text.find("\n", line_start)
    if line_end < 0:
        line_end = len(text)
    start_tag_re = _raw_xml_local_start_tag_re(local_tag)
    for match in start_tag_re.finditer(text, line_start, line_end):
        start_tag = match.group(0)
        if _raw_xml_start_tag_has_attrs(start_tag, attrs):
            return _raw_xml_local_tag_element_char_span_from_start(
                text,
                local_tag=local_tag,
                start=match.start(),
            )
    return None


def _line_start_offset(text: str, line_number: int) -> int | None:
    if line_number == 1:
        return 0
    current_line = 1
    offset = 0
    while current_line < line_number:
        newline = text.find("\n", offset)
        if newline < 0:
            return None
        offset = newline + 1
        current_line += 1
    return offset


def _raw_xml_stable_attrs(element: Any) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for name in ("eId", "name"):
        value = str(element.get(name) or "")
        if value:
            attrs[name] = value
    return attrs


def _raw_xml_start_tag_has_attrs(start_tag: str, attrs: Mapping[str, str]) -> bool:
    for name, value in attrs.items():
        if f'{name}="{value}"' not in start_tag and f"{name}='{value}'" not in start_tag:
            return False
    return True


@functools.lru_cache(maxsize=128)
def _raw_xml_local_tag_re(local_tag: str) -> re.Pattern[str]:
    return re.compile(rf"</?(?:[A-Za-z_][\w.-]*:)?{re.escape(local_tag)}\b[^>]*>")


@functools.lru_cache(maxsize=128)
def _raw_xml_local_start_tag_re(local_tag: str) -> re.Pattern[str]:
    return re.compile(rf"<(?:[A-Za-z_][\w.-]*:)?{re.escape(local_tag)}\b[^>]*>")


def _raw_xml_eid_start(text: str, *, local_tag: str, eid: str) -> int | None:
    for quote in ("\"", "'"):
        needle = f"eId={quote}{eid}{quote}"
        search_at = 0
        while True:
            attr_index = text.find(needle, search_at)
            if attr_index < 0:
                break
            start = text.rfind("<", 0, attr_index)
            end = text.find(">", attr_index)
            if start >= 0 and end >= 0:
                start_tag = text[start : end + 1]
                if re.match(rf"<(?:[A-Za-z_][\w.-]*:)?{re.escape(local_tag)}\b", start_tag):
                    return start
            search_at = attr_index + len(needle)
    return None


def _finlex_num_predicate(kind: str, tag: str, label: str) -> str:
    expr = _finlex_normalized_num_expr()
    variants = _finlex_label_variants(kind, label)
    clauses = [f"{expr}={_xpath_literal(variant)}" for variant in variants]
    if label.isdigit() and kind in {"subsection", "paragraph", "subparagraph", "item"}:
        clauses.append(
            f"(not(*[local-name()='num']) and count(preceding-sibling::*[local-name()={_xpath_literal(tag)}]) + 1 = {label})"
        )
    return " or ".join(clauses) or "false()"


def _finlex_normalized_num_expr() -> str:
    return (
        "translate(normalize-space(string(*[local-name()='num'][1])), "
        f"{_xpath_literal(_FINLEX_XPATH_TRANSLATE_FROM)}, {_xpath_literal(_FINLEX_XPATH_TRANSLATE_TO)})"
    )


def _finlex_label_variants(kind: str, label: str) -> tuple[str, ...]:
    normalized = label.strip().lower()
    if not normalized:
        return ()
    variants = {normalized}
    if kind == "chapter":
        variants.add(f"{normalized}luku")
        variants.update(_roman_label_variants(normalized, suffixes=("luku",)))
    elif kind == "part":
        variants.add(f"{normalized}osa")
        variants.add(f"{normalized}osasto")
        variants.update(_roman_label_variants(normalized, suffixes=("osa", "osasto")))
    return tuple(sorted(variants))


def _roman_label_variants(label: str, *, suffixes: tuple[str, ...]) -> set[str]:
    if not label.isdigit():
        return set()
    try:
        roman = arabic_to_roman(int(label)).lower()
    except ValueError:
        return set()
    return {roman, *(f"{roman}{suffix}" for suffix in suffixes)}


def _xpath_literal(value: str) -> str:
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    return "concat(" + ', "\'", '.join(f"'{part}'" for part in parts) + ")"


def _source_quote_payload(version: ProvisionVersion | None) -> dict[str, Any] | None:
    if version is None or version.source is None:
        return None
    raw_source_text = str(version.source.raw_text or "")
    raw_text = raw_source_text.strip()
    if not raw_text:
        return None
    start = raw_source_text.find(raw_text)
    if start < 0:
        start = 0
    bounded = raw_text[:1000]
    quote_end = start + len(bounded)
    full_end = start + len(raw_text)
    return {
        "kind": "operation_source_raw_text",
        "quote": bounded,
        "quote_hash": _sha256_text(raw_text),
        "quote_hash_semantics": "sha256(trimmed full OperationSource.raw_text)",
        "quote_truncated": len(raw_text) > len(bounded),
        "quote_char_span": [start, quote_end],
        "full_raw_text_char_span": [start, full_end],
        "char_span_basis": "OperationSource.raw_text after boundary whitespace trimming",
        "char_span_status": "operation_source_raw_text_char_span",
        "precision": "bounded_source_quote",
    }


def _operation_source_witness_payload(
    quote_payload: Mapping[str, Any],
    *,
    artifact_id: str,
    locator: str,
    artifact_digest: str,
    artifact_digest_algorithm: str,
) -> dict[str, Any]:
    bounded_preview = str(quote_payload.get("quote") or "")
    digest = (
        DigestWitness(
            digest_algorithm=artifact_digest_algorithm or "sha256",
            digest=artifact_digest,
        )
        if artifact_digest
        else None
    )
    preview_digest = (
        DigestWitness(digest_algorithm="sha256", digest=_sha256_text(bounded_preview))
        if bounded_preview
        else None
    )
    return SourceWitness(
        source_role="operation_source_raw_text",
        artifact_id=artifact_id,
        locator=locator,
        digest=digest,
        bounded_preview=bounded_preview,
        preview_digest=preview_digest,
        source_lane="finlex_source_xml",
        metadata=quote_payload,
    ).to_dict()


def _engine_payload() -> dict[str, str]:
    identity = _lawvm_code_identity()
    return {
        "producer": "lawvm",
        "build_id": identity["build_id"],
        "interface": "lawvm provision-state",
        "git_commit": identity["git_commit"],
        "git_dirty": identity["git_dirty"],
        "repository": identity["repository"],
    }


def unsupported_jurisdiction_payload(
    *,
    jurisdiction: str,
    statute_id: str,
    provision: str,
    as_of: str,
    query_type: str,
    spec_version: ProvisionStateSpecVersion = SPEC_VERSION,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "spec_version": spec_version,
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "provision_status": "unsupported_jurisdiction",
        "query": _query_payload(
            statute_id=statute_id,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=None,
        ),
        "supported_jurisdictions": ["fi"],
        "engine": _engine_payload(),
    }


def _require_address(resolution: AddressResolution) -> LegalAddress:
    if resolution.address is None:
        raise ValueError("resolved AddressResolution must carry an address")
    return resolution.address


def _sha256_canonical(value: Mapping[str, Any]) -> str:
    # allow_nan=False: a nonfinite number must fail loudly rather than hash
    # non-standard NaN/Infinity tokens an independent consumer cannot parse.
    encoded = json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return _sha256_text(encoded)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _lawvm_code_identity() -> dict[str, str]:
    repo_root = Path(__file__).resolve().parents[2]
    inside = subprocess.run(
        ("git", "-C", str(repo_root), "rev-parse", "--show-toplevel"),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    if inside.returncode != 0 or inside.stdout.strip() != str(repo_root):
        return {
            "repository": repo_root.name,
            "git_commit": "",
            "git_dirty": "unknown",
            "build_id": "",
        }
    commit = subprocess.run(
        ("git", "-C", str(repo_root), "rev-parse", "HEAD"),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ).stdout.strip()
    status = subprocess.run(
        (
            "git",
            "-C",
            str(repo_root),
            "status",
            "--porcelain",
            "--untracked-files=no",
        ),
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ).stdout.strip()
    dirty = "true" if status else "false"
    build_id = f"git:{commit}" if commit else ""
    if build_id and dirty == "true":
        build_id = f"{build_id}+dirty"
    return {
        "repository": repo_root.name,
        "git_commit": commit,
        "git_dirty": dirty,
        "build_id": build_id,
    }
