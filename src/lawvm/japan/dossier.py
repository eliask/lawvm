"""Re-projectable evidence dossier for one Japanese transition edge."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json

from lawvm.japan.amendment_ast import (
    JPAmendmentClause,
    JPSupplementaryRootCompoundPayload,
)
from lawvm.japan.checkpoint import JPCheckpointComparison
from lawvm.japan.commencement import (
    JPTemporalAssessment,
    temporal_admitted_for_operation,
)
from lawvm.japan.external_sources import JPExternalSourceEvidenceRecord
from lawvm.japan.lowering import JPLoweredClause
from lawvm.japan.replay import JPReplayGroupResult, JPReplayResult
from lawvm.japan.house_text import JPHouseManifestation
from lawvm.japan.supplementary import JPSupplementaryParse
from lawvm.japan.source_bundle import (
    JPSourceBundle,
    JPSourceManifestation,
    JPSourceSearchAttempt,
    JPSourceSearchLedger,
)
from lawvm.japan.target_resolution import JPQuoteResolution
from lawvm.japan.temporal_crosswalk import JPAct70TemporalAdmission
from lawvm.japan.temporal_scope import JPTemporalScopeDecision


@dataclass(frozen=True, slots=True)
class JPDossierCertificateLeaf:
    """Stable, non-authorizing evidence leaf derived from one dossier.

    The leaf is an export/checkpoint for review and re-projection.  It records
    the exact source/operation subjects and the receipt/audit statuses that a
    dossier currently owns; it is deliberately *not* a portable execution
    capability and never grants replay authority by existing.
    """

    certificate_id: str
    edge_id: str
    source_locator: str
    source_digest: str
    operation_id: str
    terminal_status: str
    source_replay_valid: bool
    checkpoint_agreement: bool | None
    source_search_complete: bool
    temporal_admitted: bool
    receipt_present: bool
    mutation_boundary_status: str
    observed_audit_status: str
    residual_kinds: tuple[str, ...] = ()
    rule_id: str = "japan.dossier.certificate_leaf.v1"
    portable_execution_authorization: bool = False

    def __post_init__(self) -> None:
        for name in (
            "certificate_id",
            "edge_id",
            "operation_id",
            "terminal_status",
            "mutation_boundary_status",
            "observed_audit_status",
            "rule_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPDossierCertificateLeaf.{name} must be non-empty text")
        for name in ("source_locator", "source_digest"):
            if type(getattr(self, name)) is not str:
                raise TypeError(f"JPDossierCertificateLeaf.{name} must be text")
        if type(self.source_replay_valid) is not bool:
            raise TypeError("JPDossierCertificateLeaf.source_replay_valid must be bool")
        if self.checkpoint_agreement is not None and type(self.checkpoint_agreement) is not bool:
            raise TypeError("JPDossierCertificateLeaf.checkpoint_agreement must be bool or None")
        for name in (
            "source_search_complete",
            "temporal_admitted",
            "receipt_present",
            "portable_execution_authorization",
        ):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"JPDossierCertificateLeaf.{name} must be bool")
        object.__setattr__(self, "residual_kinds", tuple(self.residual_kinds))
        if any(type(item) is not str or not item.strip() for item in self.residual_kinds):
            raise TypeError("JPDossierCertificateLeaf.residual_kinds must contain text")
        if self.portable_execution_authorization:
            raise ValueError(
                "Japan dossier certificate leaves are evidence projections, not authority"
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "certificate_id": self.certificate_id,
            "edge_id": self.edge_id,
            "rule_id": self.rule_id,
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "operation_id": self.operation_id,
            "terminal_status": self.terminal_status,
            "source_replay_valid": self.source_replay_valid,
            "checkpoint_agreement": self.checkpoint_agreement,
            "source_search_complete": self.source_search_complete,
            "temporal_admitted": self.temporal_admitted,
            "receipt_present": self.receipt_present,
            "mutation_boundary_status": self.mutation_boundary_status,
            "observed_audit_status": self.observed_audit_status,
            "residual_kinds": list(self.residual_kinds),
            "portable_execution_authorization": self.portable_execution_authorization,
        }


@dataclass(frozen=True, slots=True)
class JPTransitionDossier:
    edge_id: str
    source_bundle: JPSourceBundle
    clause: JPAmendmentClause | None
    resolution: JPQuoteResolution | None
    temporal: JPTemporalAssessment | None
    lowered: JPLoweredClause | None
    replay: JPReplayResult | JPReplayGroupResult | None
    comparison: JPCheckpointComparison | None
    terminal_status: str
    residual_kinds: tuple[str, ...]
    supplementary: JPSupplementaryParse | None = None
    external_source_evidence: JPExternalSourceEvidenceRecord | None = None
    external_source_evidence_records: tuple[JPExternalSourceEvidenceRecord, ...] = ()
    local_residual_kinds: tuple[str, ...] = ()
    clause_ids: tuple[str, ...] = ()
    temporal_scope: JPTemporalScopeDecision | None = None
    act70_temporal_admission: JPAct70TemporalAdmission | None = None

    @property
    def source_replay_valid(self) -> bool:
        """Whether this dossier satisfies the source-derived replay predicate.

        Checkpoint equality is intentionally not part of this predicate.  A
        source-backed operation must first have a complete declared source
        profile, a total/admitted manifestation, an admitted temporal branch,
        and a landed write with no replay residual.  The predicate remains a
        dossier report; the core phase-local admission carrier is what permits
        an individual operation to cross into legal state.
        """

        return bool(
            self.source_bundle.search.complete
            and self.clause is not None
            and self.lowered is not None
            and self.lowered.operation is not None
            and type(self.replay) is JPReplayResult
            and self.replay is not None
            and self.replay.applied
            and self.replay.receipt is not None
            and self.replay.admission is not None
            and not self.replay.admission.compatibility_alias
            and not self.replay.residuals
            and self.replay.invariant_account is not None
            and self.replay.invariant_account.landed_write
            and self.replay.invariant_account.mutation_boundary_proof is not None
            and self.replay.observed_audit is not None
            and self.replay.observed_audit.audit_status == "clean"
            and self.source_bundle.manifestations
            and all(item.admitted for item in self.source_bundle.manifestations)
            and self.temporal is not None
            and temporal_admitted_for_operation(self.temporal)
        )

    @property
    def checkpoint_agreement(self) -> bool | None:
        """Return comparison equality independently of replay authority."""

        return self.comparison.exact if self.comparison is not None else None

    @property
    def certificate_leaf(self) -> JPDossierCertificateLeaf:
        """Return the stable evidence leaf derived from this dossier."""

        return build_certificate_leaf(self)

    def as_dict(self) -> dict[str, object]:
        operation_id = (
            self.lowered.operation.op_id
            if self.lowered is not None and self.lowered.operation is not None
            else ""
        )
        return {
            "edge_id": self.edge_id,
            "source_bundle": self.source_bundle.as_dict(),
            "clause": _clause_dict(self.clause),
            "clause_ids": list(self.clause_ids),
            "resolution": _resolution_dict(self.resolution),
            "temporal": _temporal_dict(self.temporal),
            "temporal_scope": (
                self.temporal_scope.as_dict()
                if self.temporal_scope is not None
                else None
            ),
            "act70_temporal_admission": (
                self.act70_temporal_admission.as_dict()
                if self.act70_temporal_admission is not None
                else None
            ),
            "operation_id": operation_id,
            "lowered": _lowered_dict(self.lowered),
            "replay": (
                _replay_dict(self.replay)
                if self.replay is not None
                else None
            ),
            "comparison": self.comparison.as_dict() if self.comparison else None,
            "source_replay_valid": self.source_replay_valid,
            "checkpoint_agreement": self.checkpoint_agreement,
            "certificate_leaf": self.certificate_leaf.as_dict(),
            "supplementary": _supplementary_dict(self.supplementary),
            "external_source_evidence": (
                self.external_source_evidence.as_dict()
                if self.external_source_evidence is not None
                else None
            ),
            "external_source_evidence_records": [
                item.as_dict() for item in self.external_source_evidence_records
            ],
            "terminal_status": self.terminal_status,
            "residual_kinds": list(self.residual_kinds),
            "local_residual_kinds": list(self.local_residual_kinds),
        }


def build_quote_dossier(
    *,
    edge_id: str,
    manifestation: JPHouseManifestation,
    clause: JPAmendmentClause | None,
    resolution: JPQuoteResolution | None,
    temporal: JPTemporalAssessment | None,
    lowered: JPLoweredClause | None,
    replay: JPReplayResult | JPReplayGroupResult | None = None,
    comparison: JPCheckpointComparison | None = None,
    parse_residual_kinds: tuple[str, ...] = (),
    local_parse_residual_kinds: tuple[str, ...] | None = None,
    resolution_residual_kinds: tuple[str, ...] = (),
    temporal_residual_kinds: tuple[str, ...] = (),
    lower_residual_kinds: tuple[str, ...] = (),
    source_search_attempts: tuple[JPSourceSearchAttempt, ...] = (),
    declared_source_lanes: tuple[str, ...] = (),
    supplementary: JPSupplementaryParse | None = None,
    external_source_evidence: JPExternalSourceEvidenceRecord | None = None,
    external_source_evidence_records: tuple[JPExternalSourceEvidenceRecord, ...] = (),
    external_source_evidence_residual_kinds: tuple[str, ...] = (),
    clause_ids: tuple[str, ...] = (),
    temporal_scope: JPTemporalScopeDecision | None = None,
    temporal_scope_residual_kinds: tuple[str, ...] = (),
    act70_temporal_admission: JPAct70TemporalAdmission | None = None,
) -> JPTransitionDossier:
    """Compose the source→candidate dossier without promoting it to replay."""

    if any(
        not isinstance(item, JPExternalSourceEvidenceRecord)
        for item in external_source_evidence_records
    ):
        raise TypeError("external_source_evidence_records must contain typed records")
    if (
        act70_temporal_admission is not None
        and not isinstance(act70_temporal_admission, JPAct70TemporalAdmission)
    ):
        raise TypeError(
            "act70_temporal_admission must be JPAct70TemporalAdmission or None"
        )
    external_source_evidence_records = tuple(external_source_evidence_records)
    manifestation_residual_kinds = tuple(
        residual.kind for residual in manifestation.residuals
    )
    manifestation_blocking_residual_kinds = tuple(
        residual.kind for residual in manifestation.residuals if residual.blocking
    )
    scoped_parse_residual_kinds = (
        tuple(parse_residual_kinds)
        if local_parse_residual_kinds is None
        else tuple(local_parse_residual_kinds)
    )
    operation_temporal_clean = bool(
        temporal is not None
        and temporal_scope is not None
        and temporal_scope.status == "selected_admitted"
        and temporal_admitted_for_operation(temporal)
    )
    operation_temporal_residual_kinds = (
        () if operation_temporal_clean else tuple(temporal_residual_kinds)
    )

    source_manifestation = JPSourceManifestation(
        role="enacted_amendment_text",
        lane="house",
        locator=manifestation.locator,
        digest=manifestation.digest,
        artifact_id=manifestation.artifact_id,
        source_unit_ids=tuple(unit.unit_id for unit in manifestation.source_units),
        partition_account=manifestation.partition_account,
        span_ledger=manifestation.span_ledger,
        encoding=manifestation.encoding,
        character_count=len(manifestation.decoded_text),
        byte_map_exact=manifestation.byte_char_map.exact,
        byte_map_boundary_count=len(manifestation.byte_char_map.boundaries),
        span_ledger_complete=manifestation.span_ledger.complete,
        span_interval_count=len(manifestation.span_ledger.intervals),
        admitted=bool(
            clause is not None
            and lowered is not None
            and (lowered.operation is not None or lowered.operation_group is not None)
            and manifestation.partition_account.complete
            and manifestation.span_ledger.complete
            and manifestation.byte_char_map.exact
            and not manifestation_blocking_residual_kinds
            and not scoped_parse_residual_kinds
            and not resolution_residual_kinds
            and not operation_temporal_residual_kinds
            and not lower_residual_kinds
            and temporal is not None
            and temporal_admitted_for_operation(temporal)
        ),
        rejection_reason=(
            "source clause selection or lowering did not produce an operation"
            if clause is None
            or lowered is None
            or (lowered.operation is None and lowered.operation_group is None)
            else "source/temporal proof chain is incomplete"
            if manifestation_blocking_residual_kinds
            or scoped_parse_residual_kinds
            or resolution_residual_kinds
            or operation_temporal_residual_kinds
            or lower_residual_kinds
            or not manifestation.partition_account.complete
            or not manifestation.span_ledger.complete
            or not manifestation.byte_char_map.exact
            or temporal is None
            or not temporal_admitted_for_operation(temporal)
            else ""
        ),
    )
    attempts = (
        JPSourceSearchAttempt(
            lane="house",
            query=manifestation.locator,
            disposition=(
                "admitted" if source_manifestation.admitted else "candidate_found"
            ),
            locator=manifestation.locator,
            detail=(
                "archived House enacted-Act manifestation admitted to the "
                "dossier proof chain"
                if source_manifestation.admitted
                else "archived House enacted-Act manifestation candidate"
            ),
        ),
        *source_search_attempts,
    )
    declared_lanes = tuple(dict.fromkeys(("house", *declared_source_lanes)))
    # The House manifestation is always present, but it is only a candidate
    # lane.  A dossier may claim a complete source profile only when its caller
    # explicitly declares the additional applicable lanes and each one has a
    # non-``not_queried`` receipt.
    search = JPSourceSearchLedger(
        attempts=attempts,
        terminal_disposition="source_search_preview",
        declared_lanes=declared_lanes,
    )
    if search.complete:
        search = replace(search, terminal_disposition="source_search_lanes_accounted")
    residuals = list(manifestation_residual_kinds)
    residuals.extend(parse_residual_kinds)
    residuals.extend(resolution_residual_kinds)
    residuals.extend(temporal_residual_kinds)
    residuals.extend(lower_residual_kinds)
    if supplementary is not None:
        residuals.extend(
            "japan_supplementary_effect_unresolved"
            for effect in supplementary.effects
            if effect.kind == "unresolved"
        )
    residuals.extend(external_source_evidence_residual_kinds)
    residuals.extend(temporal_scope_residual_kinds)
    if replay is not None:
        residuals.extend(item.kind for item in replay.residuals)
    local_residuals = list(scoped_parse_residual_kinds)
    local_residuals.extend(resolution_residual_kinds)
    # Keep aggregate commencement ambiguity on the dossier's global
    # ``residual_kinds`` plane, but do not charge it to an operation whose
    # exact clause-local branch has already been source-witnessed and admitted
    # by ``operation_temporal_clean`` above.  The branch carrier is the typed
    # owner for this operation; retaining the aggregate residual locally would
    # make replay-corpus receipts claim a temporal failure that the operation
    # has already proved absent, while silently dropping it globally would
    # violate evidence conservation.
    local_residuals.extend(operation_temporal_residual_kinds)
    local_residuals.extend(lower_residual_kinds)
    if replay is not None:
        local_residuals.extend(item.kind for item in replay.residuals)
    local_residuals.extend(external_source_evidence_residual_kinds)
    local_residuals.extend(temporal_scope_residual_kinds)
    terminal_status = "source_candidate_unresolved"
    if lowered is not None and (
        lowered.operation is not None or lowered.operation_group is not None
    ):
        terminal_status = (
            "coordinate_only_candidate"
            if lowered.temporal.coordinate_only
            else "source_candidate"
        )
    if (
        replay is not None
        and replay.applied
        and (temporal is None or temporal_admitted_for_operation(temporal))
        and source_manifestation.admitted
        and not replay.residuals
    ):
        terminal_status = "replay_landed_candidate"
    return JPTransitionDossier(
        edge_id=edge_id,
        source_bundle=JPSourceBundle(
            edge_id=edge_id,
            manifestations=(source_manifestation,),
            search=search,
        ),
        clause=clause,
        resolution=resolution,
        temporal=temporal,
        lowered=lowered,
        replay=replay,
        comparison=comparison,
        terminal_status=terminal_status,
        residual_kinds=tuple(dict.fromkeys(residuals)),
        supplementary=supplementary,
        external_source_evidence=external_source_evidence,
        external_source_evidence_records=external_source_evidence_records,
        local_residual_kinds=tuple(dict.fromkeys(local_residuals)),
        clause_ids=tuple(clause_ids) if clause_ids else ((clause.clause_id,) if clause else ()),
        temporal_scope=temporal_scope,
        act70_temporal_admission=act70_temporal_admission,
    )


def build_certificate_leaf(dossier: JPTransitionDossier) -> JPDossierCertificateLeaf:
    """Project one dossier into a deterministic, non-authorizing certificate.

    The ID is content-derived from typed dossier fields rather than list order
    or rendered text.  Receipt and audit statuses are carried forward from
    their owning typed objects; this function does not re-interpret source
    prose and cannot mint an execution authorization.
    """

    if type(dossier) is not JPTransitionDossier:
        raise TypeError("build_certificate_leaf requires JPTransitionDossier")
    manifestation = dossier.source_bundle.manifestations[0] if dossier.source_bundle.manifestations else None
    replay = dossier.replay
    invariant = replay.invariant_account if replay is not None else None
    observed_audit = replay.observed_audit if replay is not None else None
    lowered_operation = (
        dossier.lowered.operation
        if dossier.lowered is not None
        else None
    )
    operation_id = lowered_operation.op_id if lowered_operation is not None else "unresolved"
    if replay is not None and type(replay) is JPReplayGroupResult:
        operation_id = replay.group.group_id
    temporal_branch_id = (
        dossier.temporal.branch_selection if dossier.temporal is not None else ""
    )
    payload = {
        "edge_id": dossier.edge_id,
        "source_locator": manifestation.locator if manifestation is not None else "",
        "source_digest": manifestation.digest if manifestation is not None else "",
        "operation_id": operation_id,
        "terminal_status": dossier.terminal_status,
        "source_replay_valid": dossier.source_replay_valid,
        "checkpoint_agreement": dossier.checkpoint_agreement,
        "source_search_complete": dossier.source_bundle.search.complete,
        "temporal_branch_id": temporal_branch_id,
        "temporal_admitted": bool(
            dossier.temporal is not None
            and temporal_admitted_for_operation(dossier.temporal)
        ),
        "receipt_present": bool(replay is not None and replay.receipt is not None),
        "mutation_boundary_status": (
            invariant.mutation_boundary_status if invariant is not None else "unavailable"
        ),
        "observed_audit_status": (
            observed_audit.audit_status if observed_audit is not None else "unavailable"
        ),
        "residual_kinds": list(dossier.residual_kinds),
    }
    certificate_id = "jp-cert:" + hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:32]
    return JPDossierCertificateLeaf(
        certificate_id=certificate_id,
        edge_id=dossier.edge_id,
        source_locator=payload["source_locator"],
        source_digest=payload["source_digest"],
        operation_id=operation_id,
        terminal_status=dossier.terminal_status,
        source_replay_valid=dossier.source_replay_valid,
        checkpoint_agreement=dossier.checkpoint_agreement,
        source_search_complete=dossier.source_bundle.search.complete,
        temporal_admitted=bool(
            dossier.temporal is not None
            and temporal_admitted_for_operation(dossier.temporal)
        ),
        receipt_present=bool(replay is not None and replay.receipt is not None),
        mutation_boundary_status=(
            invariant.mutation_boundary_status if invariant is not None else "unavailable"
        ),
        observed_audit_status=(
            observed_audit.audit_status if observed_audit is not None else "unavailable"
        ),
        residual_kinds=dossier.residual_kinds,
    )


def _replay_dict(value: JPReplayResult | JPReplayGroupResult) -> dict[str, object]:
    if isinstance(value, JPReplayGroupResult):
        return {
            "applied": value.applied,
            "receipt": True,
            "operation": {
                "group_id": value.group.group_id,
                "member_ids": [
                    member.operation.op_id for member in value.group.members
                ],
                "member_ordinals": [member.ordinal for member in value.group.members],
            },
            "findings": 0,
            "observations": 0,
            "migration_event_ids": [event.event_id for event in value.migration_events],
            "admission": None,
            "invariant_account": None,
            "transition_account": None,
            "observed_write_audit": None,
            "operation_group": {
                "group_id": value.group.group_id,
                "committed": value.committed,
                "atomic_commit_proved": value.result.atomic_commit_proved,
                "status": value.result.status.value,
                "member_ids": [
                    member.operation.op_id for member in value.group.members
                ],
            },
        }
    return {
        "applied": value.applied,
        "receipt": value.receipt is not None,
        "operation": _operation_dict(value.operation),
        "findings": len(value.findings),
        "observations": len(value.observations),
        "migration_event_ids": [event.event_id for event in value.migration_events],
        "admission": (
            value.admission.as_dict() if value.admission is not None else None
        ),
        "invariant_account": _invariant_account_dict(value.invariant_account),
        "transition_account": (
            value.transition_account.to_projection()
            if value.transition_account is not None
            else None
        ),
        "observed_write_audit": _observed_audit_dict(value.observed_audit),
    }


def _resolution_dict(value: JPQuoteResolution | None) -> dict[str, object] | None:
    if value is None:
        return None
    compound = value.compound_target
    return {
        "clause_id": value.clause_id,
        "status": value.status,
        "target_address": str(value.target_address) if value.target_address else "",
        "text_path": list(value.text_path or ()),
        "occurrence_count": value.occurrence_count,
        "candidate_count": len(value.candidates),
        "scope_rule_id": value.scope_rule_id,
        "matched_text": value.matched_text or "",
        "match_rule_id": value.match_rule_id or "",
        "reason": value.reason,
        "compound_target": (
            {
                "rule_id": compound.rule_id,
                "root": str(compound.root_address),
                "paragraph": str(compound.paragraph_address),
                "number": str(compound.number_address),
                "heading": str(compound.heading_address),
                "inserted_paragraph": str(compound.inserted_paragraph_address),
            }
            if compound is not None
            else None
        ),
    }


def _clause_dict(value: JPAmendmentClause | None) -> dict[str, object] | None:
    if value is None:
        return None
    payload = value.payload
    supplementary_payload = (
        {
            "rule_id": payload.rule_id,
            "root_reference": {
                "level": payload.root_reference.level,
                "label": payload.root_reference.label,
                "text": payload.root_reference.text,
                "root": payload.root_reference.root,
                "source_span": {
                    "unit_id": payload.root_reference.span.unit_id,
                    "char_start": payload.root_reference.span.char_start,
                    "char_end": payload.root_reference.span.char_end,
                },
            },
            "inline_heading_text": payload.inline_heading_text,
            "inline_heading_span": {
                "unit_id": payload.inline_heading_span.unit_id,
                "char_start": payload.inline_heading_span.char_start,
                "char_end": payload.inline_heading_span.char_end,
            },
            "inserted_heading_text": payload.inserted_heading_text,
            "inserted_heading_span": {
                "unit_id": payload.inserted_heading_span.unit_id,
                "char_start": payload.inserted_heading_span.char_start,
                "char_end": payload.inserted_heading_span.char_end,
            },
            "inserted_payload": {
                "kind": payload.inserted_payload.kind,
                "label": payload.inserted_payload.label,
                "text": payload.inserted_payload.text,
                "span": {
                    "unit_id": payload.inserted_payload.span.unit_id,
                    "char_start": payload.inserted_payload.span.char_start,
                    "char_end": payload.inserted_payload.span.char_end,
                },
            },
            "span": {
                "unit_id": payload.span.unit_id,
                "char_start": payload.span.char_start,
                "char_end": payload.span.char_end,
            },
            "replay_authorized": False,
        }
        if type(payload) is JPSupplementaryRootCompoundPayload
        else None
    )
    return {
        "clause_id": value.clause_id,
        "source_unit_id": value.source_unit_id,
        "source_span": {
            "unit_id": value.source_span.unit_id,
            "char_start": value.source_span.char_start,
            "char_end": value.source_span.char_end,
        },
        "target_work": (
            {
                "law_number": value.target_work.law_number,
                "text": value.target_work.text,
                "rule_id": value.target_work.rule_id,
                "source_span": {
                    "unit_id": value.target_work.span.unit_id,
                    "char_start": value.target_work.span.char_start,
                    "char_end": value.target_work.span.char_end,
                },
            }
            if value.target_work is not None
            else None
        ),
        "target_path": [
            {
                "level": ref.level,
                "label": ref.label,
                "text": ref.text,
                "root": ref.root,
                "normalization_rule_id": ref.normalization_rule_id,
            }
            for ref in value.target_path
        ],
        "amending_provision": (
            {
                "level": value.amending_provision.level,
                "label": value.amending_provision.label,
                "text": value.amending_provision.text,
                "root": value.amending_provision.root,
                "rule_id": value.amending_provision.rule_id,
                "source_span": {
                    "unit_id": value.amending_provision.span.unit_id,
                    "char_start": value.amending_provision.span.char_start,
                    "char_end": value.amending_provision.span.char_end,
                },
            }
            if value.amending_provision is not None
            else None
        ),
        "action": value.action,
        "family": value.family,
        "old_text": value.old_text.text,
        "new_text": value.new_text.text,
        "surface_text": value.surface_text,
        "anchor_relation": value.anchor_relation,
        "anchor_relation_rule_id": value.anchor_relation_rule_id,
        "payload_rule_id": value.payload_rule_id,
        "supplementary_root_compound_payload": supplementary_payload,
    }


def _lowered_dict(value: JPLoweredClause | None) -> dict[str, object] | None:
    if value is None:
        return None
    operation = value.operation
    return {
        "clause_id": value.clause_id,
        "operation": _operation_dict(operation),
        "operation_group": _operation_group_dict(value.operation_group),
        "temporal_rule": value.temporal.rule.kind,
        "source_anchor": (
            value.source_anchor.as_jsonable() if value.source_anchor is not None else None
        ),
        "temporal_event": (
            value.temporal_event.as_dict()
            if value.temporal_event is not None
            else None
        ),
        "migration_event_ids": [event.event_id for event in value.migration_events],
        "range_expansion": (
            value.range_expansion.as_dict()
            if value.range_expansion is not None
            else None
        ),
    }


def _operation_group_dict(value: object) -> dict[str, object] | None:
    """Project a typed operation group without granting it replay authority."""

    from lawvm.core.operation_group import OperationGroup

    if value is None:
        return None
    if type(value) is not OperationGroup:
        raise TypeError("Japan dossier group projection requires OperationGroup")
    return {
        "group_id": value.group_id,
        "members": [
            {
                "op_id": member.operation.op_id,
                "ordinal": member.ordinal,
                "action": str(member.operation.action),
                "target": str(member.operation.target),
                "anchor": (
                    str(member.operation.anchor)
                    if member.operation.anchor is not None
                    else ""
                ),
                "insert_order": (
                    member.operation.insert_order.value
                    if member.operation.insert_order is not None
                    else ""
                ),
            }
            for member in value.members
        ],
        "replay_authorized": False,
    }


def _operation_dict(value: object) -> dict[str, object] | None:
    """Project a core operation without making the dossier a second waist."""
    # The operation type is intentionally imported lazily: this module only
    # projects the already-typed lowering result and must not own replay shape.
    from lawvm.core.ir import LegalOperation

    if value is None:
        return None
    if not isinstance(value, LegalOperation):
        raise TypeError("Japan dossier operation projection requires LegalOperation")
    source = value.source
    patch = value.text_patch
    return {
        "op_id": value.op_id,
        "sequence": value.sequence,
        "action": str(value.action),
        "target": str(value.target),
        "anchor": str(value.anchor) if value.anchor is not None else "",
        "insert_order": (
            value.insert_order.value if value.insert_order is not None else ""
        ),
        "destination": str(value.destination) if value.destination is not None else "",
        "range_migration": (
            value.range_migration.as_dict()
            if value.range_migration is not None
            else None
        ),
        "witness_rule_id": value.witness_rule_id or "",
        "provenance_tags": list(value.provenance_tags),
        "source": (
            {
                "statute_id": source.statute_id,
                "title": source.title,
                "effective": source.effective,
                "raw_text": source.raw_text,
                "source_anchor": (
                    source.source_anchor.as_jsonable()
                    if source.source_anchor is not None
                    else None
                ),
            }
            if source is not None
            else None
        ),
        "text_patch": (
            {
                "kind": str(patch.kind),
                "match_text": patch.selector.match_text,
                "occurrence": patch.selector.occurrence,
                "replacement": patch.replacement,
            }
            if patch is not None
            else None
        ),
    }


def _invariant_account_dict(value: object) -> dict[str, object] | None:
    """Project core apply invariants without making them replay authority."""

    if value is None:
        return None
    from lawvm.core.apply_seam import ApplyInvariantAccount

    if not isinstance(value, ApplyInvariantAccount):
        raise TypeError("Japan dossier invariant projection requires ApplyInvariantAccount")
    return {
        "candidate_write": value.candidate_write,
        "landed_write": value.landed_write,
        "materializer_claim_status": value.materializer_claim_status,
        "invariant_rejection_codes": list(value.invariant_rejection_codes),
        "mutation_boundary_status": value.mutation_boundary_status,
        "mutation_boundary_proof_present": value.mutation_boundary_proof is not None,
        "receipt_totality_status": value.receipt_totality_status,
        "phase_local_admission_mode": value.phase_local_admission_mode,
        "phase_local_admission_status": value.phase_local_admission_status,
        "phase_local_admission_rule_id": value.phase_local_admission_rule_id,
        "coverage_status": value.coverage_status,
        "closure_status": value.closure_status,
        "closure_residual_codes": list(value.closure_residual_codes),
    }


def _observed_audit_dict(value: object) -> dict[str, object] | None:
    """Project the independent receipt audit as evidence, never as authority."""

    if value is None:
        return None
    from lawvm.core.observed_write_audit import ObservedWriteAudit

    if not isinstance(value, ObservedWriteAudit):
        raise TypeError("Japan dossier audit projection requires ObservedWriteAudit")
    return {
        "op_id": value.op_id,
        "audit_status": value.audit_status,
        "observed_changed_paths": [list(path) for path in value.observed_changed_paths],
        "receipt_declared_paths": [list(path) for path in value.receipt_declared_paths],
        "undeclared_paths": [list(path) for path in value.undeclared_paths],
        "unobserved_declared_paths": [
            list(path) for path in value.unobserved_declared_paths
        ],
        "matched_rule_ids": list(value.matched_rule_ids),
    }


def _temporal_dict(value: JPTemporalAssessment | None) -> dict[str, object] | None:
    if value is None:
        return None
    return {
        "revision_id": value.revision_id,
        "kind": value.rule.kind,
        "effective_date": (
            value.rule.effective_date.isoformat()
            if value.rule.effective_date is not None
            else ""
        ),
        "admitted_for_replay": value.admitted_for_replay,
        "operation_admitted_for_replay": temporal_admitted_for_operation(value),
        "coordinate_only": value.coordinate_only,
        "branch_selection": value.branch_selection,
        "applicable_branch_ids": list(value.applicable_branch_ids),
        "source_facts": [
            {
                "kind": fact.kind,
                "effective_date": (
                    fact.effective_date.isoformat()
                    if fact.effective_date is not None
                    else ""
                ),
                "source_text": fact.source_text,
                "source_unit_id": fact.source_span.unit_id,
                "source_char_start": fact.source_span.char_start,
                "source_char_end": fact.source_span.char_end,
                "appointed_by": fact.appointed_by,
                "dependency_hint": fact.dependency_hint,
                "scope": fact.scope.as_dict() if fact.scope is not None else None,
            }
            for fact in value.source_facts
        ],
        "branches": [
            {
                **branch.as_dict(),
                "source_char_start": branch.source_fact.source_span.char_start,
                "source_char_end": branch.source_fact.source_span.char_end,
            }
            for branch in value.branches
        ],
    }


def _supplementary_dict(value: JPSupplementaryParse | None) -> dict[str, object] | None:
    if value is None:
        return None
    return {
        "manifestation_id": value.manifestation_id,
        "sentence_count": value.sentence_count,
        "effects": [
            {
                "effect_id": effect.effect_id,
                "kind": effect.kind,
                "source_text": effect.source_text,
                "source_span": {
                    "unit_id": effect.source_span.unit_id,
                    "char_start": effect.source_span.char_start,
                    "char_end": effect.source_span.char_end,
                },
                "projection_role": effect.projection_role,
                "replay_authorized": effect.replay_authorized,
                "savings_rule_id": (
                    effect.savings_rule.rule_id if effect.savings_rule is not None else ""
                ),
            }
            for effect in value.effects
        ],
    }


__all__ = [
    "JPDossierCertificateLeaf",
    "JPTransitionDossier",
    "build_certificate_leaf",
    "build_quote_dossier",
]
