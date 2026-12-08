"""Select one legal-state cut from a verified history and assemble its value.

This is the materialization owner of ``LAWVM_MATERIALIZATION_CONTRACT.md``
§5-§10 for its first profile, ``BasePlusCompleteSubtreeProfile`` (§12):

    exact checked base value + VerifiedTimelineCompilation + query instant
      -> SelectedLegalStateCut (one outcome per locus, one disposition per
         candidate occurrence)
      -> SnapshotRelationSet (every nested pair of selected snapshots)
      -> pure assembly into one ``AddressClosedLegalStateValue``

The positive locus outcomes are ``SelectedVersion`` and ``RetainBaseState``.
Expiry, applicability, negative state, sparse overlay, migration and every
other family are unavailable, never a positive with warnings. A missing
checked base origin or an uncompiled history is a named prerequisite of the
unavailable outcome.

At a same-instant frontier, a checked committed contribution whose
``CommittedContributionWriteOrigin`` names the exact affected work, a target
ancestor of the locus, and that instant supersedes the base structural seed
(``fi.selected_cut.committed_contribution_overrides_base.v1``). A same-instant
retained base descendant is masked by the complete ancestor snapshot; two
independent checked contributions remain an unresolved conflict.

Assembly installs complete snapshots into the base forest by exact state-local
locus, rebuilding only the changed path (``with_children``), and closes the
result with the address-closed V1 owner. It does not execute operations, clean
text, promote topology, infer absence or consult an oracle.

``check_selected_legal_state`` is the independent checker. It re-derives every
disposition, the cut root, every relation and the expected value root by locus
arithmetic, without calling the selector or the assembly.

Nothing here grants mutation authority. ``CheckedBaseLegalState`` is the
receiving slot for the checked base origin; its one src minter is the Finnish
checked-origin adapter
``fi.frontend.checked_base_legal_state_origin``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Literal, final

from lawvm.core.address_closed_legal_state import (
    ATTACHMENTS_COMPARTMENT,
    BODY_COMPARTMENT,
    TITLE_COMPARTMENT,
    AddressClosedClosureOutcome,
    AddressClosedClosureProduced,
    AddressClosedForestInput,
    AddressClosedLegalStateValue,
    AddressClosedLocus,
    AdmittedContentComponent,
    AdmittedContentKind,
    AttachmentCompleteness,
    LegalStateScope,
    LegalTitleText,
    LocusParent,
    TitleNotEstablished,
    address_closed_child_locus,
    address_closed_legal_node_commitment,
    address_closed_legal_value_root,
    close_address_closed_legal_state,
    index_address_closed_legal_value,
)
from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT, branch_context_from_source
from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionVersion,
    ProvisionWriteOrigin,
)
from lawvm.core.semantic_types import FacetKind, StructuralAction
from lawvm.core.timeline_occurrence import (
    TimelineProducedVersionOutputRole,
    TimelineProducedVersionRow,
    _closed_address_projection_value,
    _decode_timeline_canonical_preimage,
    _iter_timeline_base_seed_nodes,
)
from lawvm.core.timeline_results import (
    GenesisInitialHistory,
    MaterializationAccount,
    MaterializationCoverage,
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    TimelineInfluenceActivation,
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    VerifiedParentReceivingSubject,
    VerifiedTimelineCompilation,
    classify_timeline_required_effect_influence,
)
from lawvm.core.required_effect_influence_adjudication import (
    RequiredEffectInfluenceAdjudication,
    RequiredEffectInfluenceDischarge,
    RequiredEffectInfluenceDischargeRefusal,
    verify_required_effect_influence_discharges,
)
from lawvm.core.stage_result import Residual
from lawvm.core.timeline_selection import VersionSelectionCoverage, VersionSelectionResult
from lawvm.core.tree_ops import with_children
from lawvm.substrate.canonical_json import canonical_json_bytes

SELECTED_LEGAL_STATE_PROFILE_V1 = "selected-legal-state-base-plus-complete-subtree-v1"
_CUT_DOMAIN = "selected-legal-state-cut-v1"
_RELATION_DOMAIN = "selected-legal-state-snapshot-relations-v1"
_REQUEST_DOMAIN = "selected-legal-state-request-v1"
_BASE_ROLES = frozenset(
    {
        TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
        TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED,
    }
)
_SNAPSHOT_ROLES = frozenset(
    {
        TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
        TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY,
    }
)
FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1 = (
    "fi.selected_cut.committed_contribution_overrides_base.v1"
)


@final
class BaseOriginMode(Enum):
    ENACTMENT_GENESIS = "enactment_genesis"
    IMPORTED_SNAPSHOT = "imported_snapshot"


@final
class SelectedLegalStatePrerequisite(StrEnum):
    """Why no cut, or no completed value, can exist."""

    MISSING_CHECKED_BASE_ORIGIN = "missing_checked_base_origin"
    BASE_ORIGIN_MISMATCH = "base_origin_mismatch"
    HISTORY_NOT_COMPILED = "history_not_compiled"
    BASE_SCOPE_MISMATCH = "base_scope_mismatch"
    WORK_MISMATCH = "work_mismatch"
    MIGRATION_FAMILY = "migration_family"
    BLOCKING_TIMELINE_ISSUES = "blocking_timeline_issues"
    RECEIVING_SUBJECT_UNAVAILABLE = "verified_parent_receiving_subject_unavailable"
    RECEIVING_SUBJECT_MISMATCH = "verified_parent_receiving_subject_mismatch"
    LOCUS_UNAVAILABLE = "locus_unavailable"
    ASSEMBLED_VALUE_NOT_CLOSED = "assembled_value_not_closed"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CheckedBaseLegalState:
    """Receiving slot for one checked base origin and its V1 value.

    The base-origin owner fills it; constructing it asserts that origin. The
    one src minter is the Finnish checked-origin adapter
    ``fi.frontend.checked_base_legal_state_origin``.
    """

    value: AddressClosedLegalStateValue
    origin_mode: BaseOriginMode
    origin_root: str

    def __post_init__(self) -> None:
        if type(self.value) is not AddressClosedLegalStateValue:
            raise TypeError("checked base requires an AddressClosedLegalStateValue")
        AddressClosedLegalStateValue.__post_init__(self.value)
        if type(self.origin_mode) is not BaseOriginMode:
            raise TypeError("origin_mode must be a BaseOriginMode")
        _require_text(self.origin_root, "origin_root")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BaseOriginUnavailable:
    """The base-origin owner reported no checked origin for this work."""

    evidence_root: str

    def __post_init__(self) -> None:
        _require_text(self.evidence_root, "evidence_root")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class HistoryNotCompiled:
    """The asking boundary runs before the history for this query exists."""


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SelectedLegalStateRequest:
    """One closed governing query. The scope fixes which value slot it fills."""

    work_id: str
    instant: str
    scope: LegalStateScope
    base: CheckedBaseLegalState | BaseOriginUnavailable
    history: VerifiedTimelineCompilation | HistoryNotCompiled
    # Internal receiving custody for a modern parent history.  It is evidence
    # only; the checked compilation remains the semantic owner.
    receiving_subject: VerifiedParentReceivingSubject | None = None

    def __post_init__(self) -> None:
        _require_text(self.work_id, "work_id")
        TimelineInfluenceQuery(
            affected_work_id=self.work_id,
            instant=self.instant,
            query_type=TimelineInfluenceQueryType.GOVERNING,
            requested_path=None,
        )
        if type(self.scope) is not LegalStateScope:
            raise TypeError("scope must be a LegalStateScope")
        if type(self.base) is not CheckedBaseLegalState and type(self.base) is not BaseOriginUnavailable:
            raise TypeError("base must be CheckedBaseLegalState or BaseOriginUnavailable")
        if type(self.history) is not VerifiedTimelineCompilation and type(self.history) is not HistoryNotCompiled:
            raise TypeError("history must be VerifiedTimelineCompilation or HistoryNotCompiled")
        if self.receiving_subject is not None and type(self.receiving_subject) is not VerifiedParentReceivingSubject:
            raise TypeError(
                "receiving_subject must be an exact VerifiedParentReceivingSubject or None"
            )


@final
class LocusOutcome(StrEnum):
    SELECTED_VERSION = "selected_version"
    RETAIN_BASE_STATE = "retain_base_state"
    VACANT = "vacant"
    OUTSIDE_QUERY_SCOPE = "outside_query_scope"
    WITHHELD_AMBIGUOUS = "withheld_ambiguous"
    UNAVAILABLE = "unavailable"


@final
class CandidateDisposition(StrEnum):
    ELIGIBLE_SELECTED = "eligible_selected"
    INACTIVE_BEFORE_QUERY = "inactive_before_query"
    EXCLUDED_BY_QUERY_SCOPE = "excluded_by_query_scope"
    SUPERSEDED_BY_EXPLICIT_RELATION = "superseded_by_explicit_relation"
    WITHHELD_CONFLICT = "withheld_conflict"
    UNAVAILABLE_FACT = "unavailable_fact"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CutCandidate:
    output_occurrence_id: str
    disposition: CandidateDisposition
    reasons: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CutLocus:
    """One timeline locus. ``state_locus`` is its base-value locus, if any."""

    address: LegalAddress
    state_locus: str | None
    outcome: LocusOutcome
    reasons: tuple[str, ...]
    candidates: tuple[CutCandidate, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SelectedLegalStateCut:
    """The base-root locus (retained base value) plus one row per timeline locus."""

    request_root: str
    base_value_root: str
    loci: tuple[CutLocus, ...]
    active_influence_roots: tuple[str, ...]
    cut_root: str

    def __post_init__(self) -> None:
        if self.cut_root != _cut_root(
            request_root=self.request_root,
            base_value_root=self.base_value_root,
            loci=self.loci,
            active_influence_roots=self.active_influence_roots,
        ):
            raise ValueError("cut_root does not commit this cut")


def selected_legal_state_cut(
    *,
    request_root: str,
    base_value_root: str,
    loci: tuple[CutLocus, ...],
    active_influence_roots: tuple[str, ...],
) -> SelectedLegalStateCut:
    """Build one cut whose root commits its rows."""
    return SelectedLegalStateCut(
        request_root=request_root,
        base_value_root=base_value_root,
        loci=loci,
        active_influence_roots=active_influence_roots,
        cut_root=_cut_root(
            request_root=request_root,
            base_value_root=base_value_root,
            loci=loci,
            active_influence_roots=active_influence_roots,
        ),
    )


def selected_legal_state_cut_complete(cut: SelectedLegalStateCut) -> bool:
    """Every locus has a positive or out-of-scope outcome and no influence is active."""
    return not cut.active_influence_roots and all(
        row.outcome
        in (LocusOutcome.SELECTED_VERSION, LocusOutcome.RETAIN_BASE_STATE, LocusOutcome.OUTSIDE_QUERY_SCOPE)
        for row in cut.loci
    )


@final
class SnapshotRelationKind(StrEnum):
    COMPLETE_ANCESTOR_MASKS_DESCENDANT = "complete_ancestor_masks_descendant"
    CONFLICT_WITHHELD = "conflict_withheld"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SnapshotRelation:
    ancestor_locus: str
    descendant_locus: str
    kind: SnapshotRelationKind


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SnapshotRelationSet:
    """Every nested pair under a selected snapshot. Non-prefix loci are disjoint."""

    selected_loci: tuple[str, ...]
    relations: tuple[SnapshotRelation, ...]
    relation_root: str

    def __post_init__(self) -> None:
        if self.relation_root != _relation_root(selected_loci=self.selected_loci, relations=self.relations):
            raise ValueError("relation_root does not commit this relation set")


def assembled_snapshot_loci(relations: SnapshotRelationSet) -> tuple[str, ...]:
    """Selected loci that no explicit relation masks."""
    masked = {row.descendant_locus for row in relations.relations}
    return tuple(locus for locus in relations.selected_loci if locus not in masked)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationCompleted:
    """The only outcome that exposes a legal value."""

    cut: SelectedLegalStateCut
    relations: SnapshotRelationSet
    value: AddressClosedLegalStateValue
    influence_discharges: tuple[RequiredEffectInfluenceDischarge, ...] = ()
    influence_discharge_refusals: tuple[
        RequiredEffectInfluenceDischargeRefusal, ...
    ] = ()

    def __post_init__(self) -> None:
        _require_influence_evidence(
            self.influence_discharges,
            self.influence_discharge_refusals,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationWithheld:
    cut: SelectedLegalStateCut
    relations: SnapshotRelationSet | None
    influence_discharges: tuple[RequiredEffectInfluenceDischarge, ...] = ()
    influence_discharge_refusals: tuple[
        RequiredEffectInfluenceDischargeRefusal, ...
    ] = ()

    def __post_init__(self) -> None:
        _require_influence_evidence(
            self.influence_discharges,
            self.influence_discharge_refusals,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationUnavailable:
    prerequisites: tuple[SelectedLegalStatePrerequisite, ...]
    cut: SelectedLegalStateCut | None
    influence_discharges: tuple[RequiredEffectInfluenceDischarge, ...] = ()
    influence_discharge_refusals: tuple[
        RequiredEffectInfluenceDischargeRefusal, ...
    ] = ()

    def __post_init__(self) -> None:
        if type(self.prerequisites) is not tuple or not self.prerequisites:
            raise ValueError("an unavailable outcome names at least one prerequisite")
        _require_influence_evidence(
            self.influence_discharges,
            self.influence_discharge_refusals,
        )


SelectedLegalStateOutcome = MaterializationCompleted | MaterializationWithheld | MaterializationUnavailable


def _compute_selected_legal_state_admitted(
    request: SelectedLegalStateRequest,
    *,
    influence_adjudications: tuple[
        RequiredEffectInfluenceAdjudication, ...
    ] = (),
) -> SelectedLegalStateOutcome:
    """Select, relate and assemble one legal value, or name why not."""

    if type(request) is not SelectedLegalStateRequest:
        raise TypeError("selection requires a SelectedLegalStateRequest")
    if type(influence_adjudications) is not tuple or any(
        type(adjudication) is not RequiredEffectInfluenceAdjudication
        for adjudication in influence_adjudications
    ):
        raise TypeError(
            "influence adjudications must be an exact typed tuple"
        )
    missing = _selected_legal_state_prerequisites_bound(request)
    base, history = request.base, request.history
    if missing or type(base) is not CheckedBaseLegalState or type(history) is not VerifiedTimelineCompilation:
        return MaterializationUnavailable(
            prerequisites=missing or (SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED,),
            cut=None,
        )
    discharges, refusals = verify_required_effect_influence_discharges(
        influences=history.required_effect_influence_account.influences,
        adjudications=influence_adjudications,
        expected_influence_account_root=(
            history.required_effect_influence_account.influence_account_root
        ),
        expected_history_input_root=history.input_account.account_root,
    )
    discharged_roots = frozenset(
        discharge.influence_root for discharge in discharges
    )
    subject = (
        _subject(
            request,
            base,
            history,
            discharged_influence_roots=discharged_roots,
        )
        if discharged_roots
        else _subject(request, base, history)
    )
    cut = selected_legal_state_cut(
        request_root=selected_legal_state_request_root(request),
        base_value_root=base.value.value_root,
        loci=tuple(_select_locus(row, request.instant) for row in subject.loci),
        active_influence_roots=subject.active_influence_roots,
    )
    if any(row.outcome is LocusOutcome.UNAVAILABLE for row in cut.loci):
        return MaterializationUnavailable(
            prerequisites=(SelectedLegalStatePrerequisite.LOCUS_UNAVAILABLE,),
            cut=cut,
            influence_discharges=discharges,
            influence_discharge_refusals=refusals,
        )
    if any(row.outcome is LocusOutcome.VACANT for row in cut.loci):
        # V1 has no explicit negative-occupancy component. The cut retains the
        # checked vacancy, but a completed value must wait for that profile.
        return MaterializationWithheld(
            cut=cut,
            relations=None,
            influence_discharges=discharges,
            influence_discharge_refusals=refusals,
        )
    if not selected_legal_state_cut_complete(cut):
        return MaterializationWithheld(
            cut=cut,
            relations=None,
            influence_discharges=discharges,
            influence_discharge_refusals=refusals,
        )
    relations = _relate(cut, subject)
    if any(row.kind is SnapshotRelationKind.CONFLICT_WITHHELD for row in relations.relations):
        return MaterializationWithheld(
            cut=cut,
            relations=relations,
            influence_discharges=discharges,
            influence_discharge_refusals=refusals,
        )
    assembled = _assemble(base.value, cut, relations, subject)
    if type(assembled) is not AddressClosedClosureProduced:
        return MaterializationUnavailable(
            prerequisites=(SelectedLegalStatePrerequisite.ASSEMBLED_VALUE_NOT_CLOSED,),
            cut=cut,
            influence_discharges=discharges,
            influence_discharge_refusals=refusals,
        )
    return MaterializationCompleted(
        cut=cut,
        relations=relations,
        value=assembled.value,
        influence_discharges=discharges,
        influence_discharge_refusals=refusals,
    )


def compute_selected_legal_state(
    request: SelectedLegalStateRequest,
    *,
    influence_adjudications: tuple[
        RequiredEffectInfluenceAdjudication, ...
    ] = (),
) -> SelectedLegalStateOutcome:
    """Select one value from premises already admitted by this owner.

    A parent receiving subject carried in a public request is evidence only.
    It is not an admission of the original/base relation.  The frontend
    assembly owns that admission and invokes the private same-attempt
    computation after the checked base and timeline owners have run.
    """

    if type(request) is not SelectedLegalStateRequest:
        raise TypeError("selection requires a SelectedLegalStateRequest")
    if type(request.history) is VerifiedTimelineCompilation and request.history.parent_output_binding is not None:
        missing = selected_legal_state_prerequisites(request)
        return MaterializationUnavailable(
            prerequisites=missing or (
                SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,
            ),
            cut=None,
        )
    return _compute_selected_legal_state_admitted(
        request,
        influence_adjudications=influence_adjudications,
    )


def selected_legal_state_prerequisites(
    request: SelectedLegalStateRequest,
) -> tuple[SelectedLegalStatePrerequisite, ...]:
    """Return prerequisites for a public request without admitting a carrier.

    A parent request's ``receiving_subject`` is deliberately not sufficient:
    the frontend admission owns the exact original, full base, and checked
    origin before it calls the private computation.
    """

    if type(request) is not SelectedLegalStateRequest:
        raise TypeError("prerequisites require a SelectedLegalStateRequest")
    missing = list(selected_legal_state_premise_prerequisites(
        work_id=request.work_id, scope=request.scope, base=request.base, history=request.history
    ))
    if type(request.history) is VerifiedTimelineCompilation and request.history.parent_output_binding is not None:
        receiving_missing = _public_parent_receiving_subject_prerequisites(request)
        missing.extend(receiving_missing)
    return tuple(missing)


def _selected_legal_state_prerequisites_bound(
    request: SelectedLegalStateRequest,
) -> tuple[SelectedLegalStatePrerequisite, ...]:
    """Check a subject freshly returned by the receiving owner."""

    missing = list(selected_legal_state_premise_prerequisites(
        work_id=request.work_id, scope=request.scope, base=request.base, history=request.history
    ))
    if type(request.history) is VerifiedTimelineCompilation and request.history.parent_output_binding is not None:
        missing.extend(_verified_parent_receiving_subject_prerequisites(request))
    return tuple(missing)


def _public_parent_receiving_subject_prerequisites(
    request: SelectedLegalStateRequest,
) -> tuple[SelectedLegalStatePrerequisite, ...]:
    """Report why a caller-held subject cannot qualify a public parent request."""

    if request.receiving_subject is None:
        return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_UNAVAILABLE,)
    return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)


def _verified_parent_receiving_subject_prerequisites(
    request: SelectedLegalStateRequest,
) -> tuple[SelectedLegalStatePrerequisite, ...]:
    """Check the internal receiving subject returned by the owner."""

    history = request.history
    if type(history) is not VerifiedTimelineCompilation:
        return ()
    subject = request.receiving_subject
    if subject is None:
        return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_UNAVAILABLE,)
    if not subject.matches_history(history):
        return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)
    if subject.base.statute_id != request.work_id:
        return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)
    base = request.base
    if type(base) is not CheckedBaseLegalState:
        return ()
    if base.value.scope is LegalStateScope.FULL_WORK:
        # The receiving subject retains the original full ``IRStatute`` for
        # custody.  ``base.value`` is its checked, normalized legal-state
        # view, whose body can deliberately omit documentary hcontainers.
        # The checked-base owner already binds that normalized value to this
        # exact raw replay base; comparing raw and normalized bodies here
        # would reject a valid parent for representation reasons.
        if base.value.title is None:
            return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)
        if subject.base.title and subject.base.title != base.value.title.text:
            return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)
        if subject.base.supplements and subject.base.supplements != base.value.attachments:
            return (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)
    return ()


def selected_legal_state_premise_prerequisites(
    *,
    work_id: str,
    scope: LegalStateScope,
    base: CheckedBaseLegalState | BaseOriginUnavailable,
    history: VerifiedTimelineCompilation | HistoryNotCompiled,
) -> tuple[SelectedLegalStatePrerequisite, ...]:
    """The premise half of the cut owner, for a boundary that has no query instant.

    The prerequisites do not depend on the instant. A boundary before history
    compilation asks this relation instead of assuming its answer.
    """

    missing: list[SelectedLegalStatePrerequisite] = []
    if type(base) is BaseOriginUnavailable:
        missing.append(SelectedLegalStatePrerequisite.MISSING_CHECKED_BASE_ORIGIN)
    elif type(base) is CheckedBaseLegalState:
        if base.value.scope is not scope:
            missing.append(SelectedLegalStatePrerequisite.BASE_SCOPE_MISMATCH)
        if base.value.state.work_reference != work_id:
            missing.append(SelectedLegalStatePrerequisite.WORK_MISMATCH)
    if type(history) is HistoryNotCompiled:
        missing.append(SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED)
    elif type(history) is VerifiedTimelineCompilation:
        # Recompute the carrier's own joins at this receiving boundary.
        VerifiedTimelineCompilation.__post_init__(history)
        if history.parent_output_binding is None:
            history.finish_bundle.require_frozen_consistency()
        # A verified parent has already admitted and snapshotted its serving
        # map.  Rechecking the caller-backed map here would make selection
        # depend on a post-admission mutation instead of that subject.
        if (
            history.input_account.base_statute_id != work_id
            and SelectedLegalStatePrerequisite.WORK_MISMATCH not in missing
        ):
            missing.append(SelectedLegalStatePrerequisite.WORK_MISMATCH)
        if history.input_account.migration_event_count:
            missing.append(SelectedLegalStatePrerequisite.MIGRATION_FAMILY)
        if type(history.history_input) is GenesisInitialHistory:
            if type(base) is CheckedBaseLegalState and (
                base.origin_mode is not BaseOriginMode.ENACTMENT_GENESIS
                or base.origin_root
                != history.history_input.checked_origin_root
            ):
                missing.append(
                    SelectedLegalStatePrerequisite.BASE_ORIGIN_MISMATCH
                )
    return tuple(missing)


def selected_legal_state_request_root(request: SelectedLegalStateRequest) -> str:
    base, history = request.base, request.history
    if type(base) is CheckedBaseLegalState:
        base_part = {"mode": base.origin_mode.value, "origin": base.origin_root, "value": base.value.value_root}
    elif type(base) is BaseOriginUnavailable:
        base_part = {"unavailable": base.evidence_root}
    else:
        raise TypeError("unknown base premise")
    if type(history) is VerifiedTimelineCompilation:
        history_input = history.history_input
        history_part = {
            "input": history.input_account.account_root,
            "output": history.frozen_output_product.root_inventory.output_account.baseline_root,
        }
        if type(history_input) is GenesisInitialHistory:
            history_part["genesis_input"] = history_input.history_input_root
    elif type(history) is HistoryNotCompiled:
        history_part = {"not_compiled": True}
    else:
        raise TypeError("unknown history premise")
    return leaf_hash(
        _REQUEST_DOMAIN,
        {
            "base": base_part,
            "history": history_part,
            "instant": request.instant,
            "mode": TimelineInfluenceQueryType.GOVERNING.value,
            "profile": SELECTED_LEGAL_STATE_PROFILE_V1,
            "scope": request.scope.value,
            "work": request.work_id,
        },
    )


# --- subject: admitted candidate occurrences and the base crosswalk ---------


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SubjectCandidate:
    output_occurrence_id: str
    role: TimelineProducedVersionOutputRole
    enriched: bool
    version: ProvisionVersion


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _SubjectLocus:
    work_id: str
    address: LegalAddress
    state_locus: str | None
    crosswalk_reasons: tuple[str, ...]
    base_node: IRNode | None
    base_title: LegalTitleText | None
    candidates: tuple[_SubjectCandidate, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _Subject:
    loci: tuple[_SubjectLocus, ...]
    active_influence_roots: tuple[str, ...]


def _subject(
    request: SelectedLegalStateRequest,
    base: CheckedBaseLegalState,
    history: VerifiedTimelineCompilation,
    *,
    discharged_influence_roots: frozenset[str] = frozenset(),
) -> _Subject:
    """Borrow the admitted placement join and the base crosswalk once."""

    placements = _decode_timeline_canonical_preimage(history.frozen_output_product.placement_relation_projection)
    if not isinstance(placements, dict) or not isinstance(placements.get("placements"), list):
        raise ValueError("admitted placement relation is unavailable")
    outputs = {row.output_key.key_root: row for row in history.finish_bundle.produced_version_population.rows}
    occurrence_at: dict[tuple[bytes, int], str] = {}
    for placement in placements["placements"]:
        if not isinstance(placement, dict):
            raise TypeError("admitted placement must be an object")
        coordinate, key = placement["coordinate"], placement["output_occurrence_id"]
        if type(coordinate) is not int or type(key) is not str:
            raise TypeError("admitted placement coordinate/key must be exact")
        occurrence_at[(canonical_json_bytes(placement["address"]), coordinate)] = key
    value = base.value
    index = index_address_closed_legal_value(value)
    loci_by_node: dict[int, list[str]] = {}
    for locus_id, node in index.node_by_locus.items():
        loci_by_node.setdefault(id(node), []).append(locus_id)
    receiving_subject = request.receiving_subject
    if history.parent_output_binding is not None:
        if (
            type(receiving_subject) is not VerifiedParentReceivingSubject
            or not receiving_subject.matches_history(history)
        ):
            raise ValueError("selected-state subject lost the verified parent serving snapshot")
        # Use the checked value's normalized representation for the address
        # crosswalk.  The raw full statute is retained in the receiving
        # subject for custody and identity, but its documentary wrapper nodes
        # are not the nodes indexed by the checked value.
        view = IRStatute(
            statute_id=value.state.work_reference,
            title=value.title.text if value.title is not None else "",
            body=value.body,
            supplements=value.attachments,
        )
        serving_timelines = receiving_subject.serving_timelines
    else:
        view = IRStatute(
            statute_id=value.state.work_reference,
            title="",
            body=value.body,
            supplements=value.attachments,
        )
        serving_timelines = history.timelines
    crosswalk: dict[LegalAddress, list[str]] = {}
    for address, node in _iter_timeline_base_seed_nodes(view):
        address_loci = crosswalk.setdefault(address, [])
        # A seed node the closed value does not index adds no locus; the
        # address then reports missing_topology below.
        if id(node) in loci_by_node:
            address_loci.extend(loci_by_node[id(node)])
    rows: list[_SubjectLocus] = []
    for address, timeline in sorted(
        serving_timelines.items(), key=lambda item: canonical_json_bytes(_closed_address_projection_value(item[0]))
    ):
        address_key = canonical_json_bytes(_closed_address_projection_value(address))
        candidates = tuple(
            _SubjectCandidate(
                output_occurrence_id=occurrence_at[(address_key, coordinate)],
                role=outputs[occurrence_at[(address_key, coordinate)]].output_role,
                enriched=outputs[occurrence_at[(address_key, coordinate)]].enrichment_chain_root is not None,
                version=version,
            )
            for coordinate, version in enumerate(timeline.versions)
        )
        state_locus: str | None = None
        reasons: tuple[str, ...] = ()
        base_node: IRNode | None = None
        base_title: LegalTitleText | None = None
        if address.special is not None:
            if address.special is not FacetKind.HEADING or address.path:
                reasons = ("facet_family",)
            elif request.scope is LegalStateScope.FULL_WORK:
                state_locus, base_title = TITLE_COMPARTMENT + ":", value.title
        elif address not in crosswalk:
            reasons = ("missing_topology",)
        else:
            matches = crosswalk[address]
            if len(matches) == 1:
                (state_locus,) = matches
                base_node = index.node_by_locus[state_locus]
            elif matches:
                reasons = ("topology_crosswalk_ambiguous",)
            else:
                reasons = ("missing_topology",)
        rows.append(
            _SubjectLocus(
                work_id=request.work_id,
                address=address,
                state_locus=state_locus,
                crosswalk_reasons=reasons,
                base_node=base_node,
                base_title=base_title,
                candidates=candidates,
            )
        )
    query = TimelineInfluenceQuery(
        affected_work_id=request.work_id,
        instant=request.instant,
        query_type=TimelineInfluenceQueryType.GOVERNING,
        requested_path=None,
    )
    active = tuple(
        influence.influence_root
        for influence in history.required_effect_influence_account.influences
        if influence.influence_root not in discharged_influence_roots
        if classify_timeline_required_effect_influence(influence=influence, query=query)
        is TimelineInfluenceActivation.ACTIVE
    )
    return _Subject(loci=tuple(rows), active_influence_roots=active)


def _exact_source_backed_permanent_repeal(
    version: ProvisionVersion,
    address: LegalAddress,
) -> bool:
    """A complete permanent repeal of exactly this locus, not a tombstone shell."""

    origin = version.replay_origin
    return (
        version.content is None
        and version.variant_kind == "permanent"
        and not version.expires
        and not version.applicability
        and version.source is not None
        and type(origin) is ProvisionWriteOrigin
        and origin.action is StructuralAction.REPEAL
        and origin.original_target == address
        and origin.landed_target == address
    )


def _candidate_reasons(
    candidate: _SubjectCandidate,
    address: LegalAddress,
) -> tuple[str, ...]:
    version = candidate.version
    exact_repeal = _exact_source_backed_permanent_repeal(version, address)
    reasons: list[str] = []
    if candidate.role not in _BASE_ROLES and candidate.role not in _SNAPSHOT_ROLES:
        reasons.append("output_family")
    if candidate.enriched:
        reasons.append("enrichment")
    if version.applicability:
        reasons.append("scoped_version")
    if version.content is None and not exact_repeal:
        reasons.append("negative_snapshot")
    if candidate.role in _SNAPSHOT_ROLES:
        if not exact_repeal and version.snapshot_ownership != "complete_subtree":
            reasons.append("snapshot_ownership")
        if version.source is not None and branch_context_from_source(version.source) != DEFAULT_ENACTED_CONTEXT:
            reasons.append("source_branch")
    return tuple(reasons)


def _committed_contribution_overrides_base(
    row: _SubjectLocus,
    frontier: list[_SubjectCandidate],
) -> tuple[_SubjectCandidate, _SubjectCandidate, str] | None:
    """Return the exact explicit-relation override for one same-instant pair."""

    if (
        len(frontier) != 2
        or row.address.special is not None
        or not row.address.path
    ):
        return None
    base = [candidate for candidate in frontier if candidate.role in _BASE_ROLES]
    contribution = [
        candidate
        for candidate in frontier
        if candidate.role
        is TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
    ]
    if len(base) != 1 or len(contribution) != 1:
        return None
    winner = contribution[0]
    loser = base[0]
    origin = winner.version.replay_origin
    if type(origin) is not CommittedContributionWriteOrigin:
        return None
    target_path = origin.resolved_target_path
    if (
        not target_path
        or origin.affected_work_id != row.work_id
        or origin.affecting_work_id == origin.affected_work_id
        or origin.transition_instant != winner.version.effective
        or winner.version.effective != loser.version.effective
        or row.address.path[: len(target_path)] != target_path
    ):
        return None
    return winner, loser, FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1


def _select_locus(row: _SubjectLocus, instant: str) -> CutLocus:
    if row.address.special is not None and row.state_locus is None and not row.crosswalk_reasons:
        return _cut_locus(
            row.address,
            None,
            LocusOutcome.OUTSIDE_QUERY_SCOPE,
            (),
            tuple(
                _cut_candidate(c.output_occurrence_id, CandidateDisposition.EXCLUDED_BY_QUERY_SCOPE, ())
                for c in row.candidates
            ),
        )
    dispositions: dict[str, tuple[CandidateDisposition, tuple[str, ...]]] = {}
    eligible: list[_SubjectCandidate] = []
    for candidate in row.candidates:
        if candidate.version.effective > instant:
            dispositions[candidate.output_occurrence_id] = (CandidateDisposition.INACTIVE_BEFORE_QUERY, ())
            continue
        reasons = _candidate_reasons(candidate, row.address)
        if reasons:
            dispositions[candidate.output_occurrence_id] = (CandidateDisposition.UNAVAILABLE_FACT, reasons)
            continue
        eligible.append(candidate)
    locus_reasons = list(row.crosswalk_reasons)
    outcome = LocusOutcome.UNAVAILABLE
    if any(item[0] is CandidateDisposition.UNAVAILABLE_FACT for item in dispositions.values()):
        locus_reasons.append("unavailable_candidate")
    if not eligible:
        locus_reasons.append("no_state_at_query_unproved")
    else:
        latest = max(candidate.version.effective for candidate in eligible)
        frontier = [candidate for candidate in eligible if candidate.version.effective == latest]
        candidate_rule_reasons: dict[str, tuple[str, ...]] = {}
        override = _committed_contribution_overrides_base(row, frontier)
        if override is not None:
            winner, loser, rule_id = override
            frontier = [winner]
            candidate_rule_reasons[winner.output_occurrence_id] = (rule_id,)
            candidate_rule_reasons[loser.output_occurrence_id] = (rule_id,)
        frontier_ids = {candidate.output_occurrence_id for candidate in frontier}
        for candidate in eligible:
            disposition = (
                (
                    CandidateDisposition.WITHHELD_CONFLICT
                    if len(frontier) > 1
                    else CandidateDisposition.ELIGIBLE_SELECTED
                )
                if candidate.output_occurrence_id in frontier_ids
                else CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION
            )
            dispositions[candidate.output_occurrence_id] = (
                disposition,
                _candidate_rule_reasons(
                    candidate_rule_reasons, candidate.output_occurrence_id
                ),
            )
        if len(frontier) > 1:
            if not locus_reasons:
                outcome = LocusOutcome.WITHHELD_AMBIGUOUS
            locus_reasons.append("equal_rank_frontier")
        elif not locus_reasons:
            outcome, extra = _selected_outcome(row, frontier[0])
            locus_reasons.extend(extra)
    return _cut_locus(
        row.address,
        row.state_locus,
        outcome,
        tuple(sorted(set(locus_reasons))),
        tuple(_cut_candidate(c.output_occurrence_id, *dispositions[c.output_occurrence_id]) for c in row.candidates),
    )


def _selected_outcome(row: _SubjectLocus, selected: _SubjectCandidate) -> tuple[LocusOutcome, tuple[str, ...]]:
    content = selected.version.content
    if _exact_source_backed_permanent_repeal(
        selected.version, row.address
    ):
        return LocusOutcome.VACANT, ("exact_permanent_whole_node_repeal",)
    if selected.role in _BASE_ROLES:
        if row.base_title is not None:
            if content is None or content.text != row.base_title.text:
                return LocusOutcome.UNAVAILABLE, ("history_base_mismatch",)
            return LocusOutcome.RETAIN_BASE_STATE, ()
        if row.base_node is None or content != row.base_node:
            return LocusOutcome.UNAVAILABLE, ("history_base_mismatch",)
        return LocusOutcome.RETAIN_BASE_STATE, ()
    if row.base_title is not None:
        return LocusOutcome.UNAVAILABLE, ("title_amendment_family",)
    return LocusOutcome.SELECTED_VERSION, ()


def _cut_candidate(
    output_occurrence_id: str, disposition: CandidateDisposition, reasons: tuple[str, ...]
) -> CutCandidate:
    return CutCandidate(output_occurrence_id=output_occurrence_id, disposition=disposition, reasons=reasons)


def _candidate_rule_reasons(
    candidate_rule_reasons: Mapping[str, tuple[str, ...]], output_occurrence_id: str
) -> tuple[str, ...]:
    """Return the named rule reasons for one occurrence, or no extra reason."""

    return (
        candidate_rule_reasons[output_occurrence_id]
        if output_occurrence_id in candidate_rule_reasons
        else ()
    )


def _cut_locus(
    address: LegalAddress,
    state_locus: str | None,
    outcome: LocusOutcome,
    reasons: tuple[str, ...],
    candidates: tuple[CutCandidate, ...],
) -> CutLocus:
    return CutLocus(address=address, state_locus=state_locus, outcome=outcome, reasons=reasons, candidates=candidates)


# --- relations and assembly -------------------------------------------------


def _is_descendant(locus: str, ancestor: str) -> bool:
    if ancestor.endswith(":"):
        return locus.startswith(ancestor) and locus != ancestor
    return locus.startswith(ancestor + "/")


def _chosen(row: CutLocus, source: _SubjectLocus) -> _SubjectCandidate:
    return next(
        candidate
        for candidate, decision in zip(source.candidates, row.candidates, strict=True)
        if decision.disposition is CandidateDisposition.ELIGIBLE_SELECTED
    )


def _relate(cut: SelectedLegalStateCut, subject: _Subject) -> SnapshotRelationSet:
    """Relate each selected snapshot to every selected or retained descendant.

    A complete snapshot masks a descendant whose governing version is strictly
    older, and a same-instant descendant that still retains the base state:
    the ancestor is a complete replacement of that subtree, so the retained
    base descendant is not an independent later version. A newer or equal
    *selected* descendant would be an overlay; this profile has no owner for
    that relation and withholds it.
    """

    effective: dict[str, str] = {}
    selected: list[str] = []
    retained: set[str] = set()
    for row, source in zip(cut.loci, subject.loci, strict=True):
        if row.state_locus is None or row.outcome not in (
            LocusOutcome.SELECTED_VERSION,
            LocusOutcome.RETAIN_BASE_STATE,
        ):
            continue
        effective[row.state_locus] = _chosen(row, source).version.effective
        if row.outcome is LocusOutcome.SELECTED_VERSION:
            selected.append(row.state_locus)
        else:
            retained.add(row.state_locus)
    relations: list[SnapshotRelation] = []
    for ancestor in sorted(selected):
        for descendant in sorted(effective):
            if _is_descendant(descendant, ancestor):
                kind = (
                    SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT
                    if effective[descendant] < effective[ancestor]
                    or (
                        descendant in retained
                        and effective[descendant] == effective[ancestor]
                    )
                    else SnapshotRelationKind.CONFLICT_WITHHELD
                )
                relations.append(SnapshotRelation(ancestor_locus=ancestor, descendant_locus=descendant, kind=kind))
    selected_loci = tuple(sorted(selected))
    relation_rows = tuple(relations)
    return SnapshotRelationSet(
        selected_loci=selected_loci,
        relations=relation_rows,
        relation_root=_relation_root(selected_loci=selected_loci, relations=relation_rows),
    )


def _install(root: IRNode, path: tuple[int, ...], content: IRNode) -> IRNode:
    """Replace one exact locus; only the path to it is rebuilt."""

    if not path:
        return content
    children = list(root.children)
    children[path[0]] = _install(children[path[0]], path[1:], content)
    return with_children(root, children)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ForestLocusPath:
    """Where one closed locus sits: compartment, root index, child path."""

    compartment: str
    root_index: int
    path: tuple[int, ...]


def _locus_index(text: str) -> int:
    """Parse one state-local locus position from ASCII decimal digits."""

    digits = text
    if not digits or not digits.isascii() or not digits.isdecimal():
        raise ValueError(f"state-local locus position is not ASCII decimal: {text!r}")
    return int(digits)


def _locus_path(locus: str) -> _ForestLocusPath:
    compartment, _, tail = locus.partition(":")
    steps = tuple(_locus_index(step) for step in tail.split("/")) if tail else ()
    if compartment == BODY_COMPARTMENT:
        return _ForestLocusPath(compartment=compartment, root_index=0, path=steps)
    if compartment == ATTACHMENTS_COMPARTMENT and steps:
        return _ForestLocusPath(compartment=compartment, root_index=steps[0], path=steps[1:])
    raise ValueError(f"selected snapshot names no forest locus: {locus}")


def _assemble(
    base: AddressClosedLegalStateValue,
    cut: SelectedLegalStateCut,
    relations: SnapshotRelationSet,
    subject: _Subject,
) -> AddressClosedClosureOutcome:
    content = {
        row.state_locus: _chosen(row, source).version.content
        for row, source in zip(cut.loci, subject.loci, strict=True)
        if row.outcome is LocusOutcome.SELECTED_VERSION and row.state_locus is not None
    }
    body = base.body
    attachments = list(base.attachments)
    for locus in assembled_snapshot_loci(relations):
        snapshot = content[locus]
        if snapshot is None:
            raise ValueError("selected snapshot has no content")
        place = _locus_path(locus)
        if place.compartment == BODY_COMPARTMENT:
            body = _install(body, place.path, snapshot)
        else:
            attachments[place.root_index] = _install(attachments[place.root_index], place.path, snapshot)
    return close_address_closed_legal_state(
        AddressClosedForestInput(
            work_reference=base.state.work_reference,
            expression_reference=base.state.expression_reference,
            scope=base.scope,
            title=base.title if base.title is not None else TitleNotEstablished(reason="body fragment"),
            body=body,
            attachments=tuple(attachments),
            attachment_completeness=AttachmentCompleteness.COMPLETE,
            documentary=(),
        )
    )


# --- roots ------------------------------------------------------------------


def _cut_root(
    *,
    request_root: str,
    base_value_root: str,
    loci: tuple[CutLocus, ...],
    active_influence_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        _CUT_DOMAIN,
        {
            "active_influences": list(active_influence_roots),
            "base_value": base_value_root,
            "loci": [
                {
                    "address": _closed_address_projection_value(row.address),
                    "candidates": [
                        [c.output_occurrence_id, c.disposition.value, list(c.reasons)] for c in row.candidates
                    ],
                    "outcome": row.outcome.value,
                    "reasons": list(row.reasons),
                    "state_locus": row.state_locus,
                }
                for row in loci
            ],
            "profile": SELECTED_LEGAL_STATE_PROFILE_V1,
            "request": request_root,
        },
    )


def _relation_root(*, selected_loci: tuple[str, ...], relations: tuple[SnapshotRelation, ...]) -> str:
    return leaf_hash(
        _RELATION_DOMAIN,
        {
            "relations": [[r.ancestor_locus, r.descendant_locus, r.kind.value] for r in relations],
            "selected": list(selected_loci),
        },
    )


def _require_text(value: str, label: str) -> None:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{label} must be nonempty text")


def _require_influence_evidence(
    discharges: tuple[RequiredEffectInfluenceDischarge, ...],
    refusals: tuple[RequiredEffectInfluenceDischargeRefusal, ...],
) -> None:
    if type(discharges) is not tuple or any(
        type(discharge) is not RequiredEffectInfluenceDischarge
        for discharge in discharges
    ):
        raise TypeError(
            "influence discharges must be an exact typed tuple"
        )
    if type(refusals) is not tuple or any(
        type(refusal) is not RequiredEffectInfluenceDischargeRefusal
        for refusal in refusals
    ):
        raise TypeError(
            "influence discharge refusals must be an exact typed tuple"
        )


# --- independent checker ------------------------------------------------------


def _check_selected_legal_state_admitted(
    request: SelectedLegalStateRequest,
    outcome: SelectedLegalStateOutcome,
    *,
    influence_adjudications: tuple[
        RequiredEffectInfluenceAdjudication, ...
    ] = (),
) -> tuple[str, ...]:
    """Recompute the outcome from the request; return every disagreement.

    Shares the admitted subject join and canonical codecs, never the selector,
    relation or assembly. The expected value root comes from locus arithmetic
    over the base value and each snapshot, not from rebuilding the tree.
    """

    if type(request) is not SelectedLegalStateRequest:
        raise TypeError("check requires a SelectedLegalStateRequest")
    if type(influence_adjudications) is not tuple or any(
        type(adjudication) is not RequiredEffectInfluenceAdjudication
        for adjudication in influence_adjudications
    ):
        raise TypeError(
            "influence adjudications must be an exact typed tuple"
        )
    errors: set[str] = set()
    missing = _selected_legal_state_prerequisites_bound(request)
    base, history = request.base, request.history
    if missing or type(base) is not CheckedBaseLegalState or type(history) is not VerifiedTimelineCompilation:
        expected = missing or (SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED,)
        if (
            type(outcome) is not MaterializationUnavailable
            or outcome.prerequisites != expected
            or outcome.cut is not None
        ):
            errors.add("prerequisites")
        return tuple(sorted(errors))
    discharges, refusals = verify_required_effect_influence_discharges(
        influences=history.required_effect_influence_account.influences,
        adjudications=influence_adjudications,
        expected_influence_account_root=(
            history.required_effect_influence_account.influence_account_root
        ),
        expected_history_input_root=history.input_account.account_root,
    )
    discharged_roots = frozenset(
        discharge.influence_root for discharge in discharges
    )
    subject = (
        _subject(
            request,
            base,
            history,
            discharged_influence_roots=discharged_roots,
        )
        if discharged_roots
        else _subject(request, base, history)
    )
    if outcome.influence_discharges != discharges:
        errors.add("influence_discharges")
    if outcome.influence_discharge_refusals != refusals:
        errors.add("influence_discharge_refusals")
    if type(outcome) is MaterializationUnavailable and outcome.cut is None:
        return ("prerequisites",)
    cut = outcome.cut
    if type(cut) is not SelectedLegalStateCut:
        return ("cut_species",)
    if cut.request_root != selected_legal_state_request_root(request) or cut.base_value_root != base.value.value_root:
        errors.add("cut_subject")
    if (
        _cut_root(
            request_root=cut.request_root,
            base_value_root=cut.base_value_root,
            loci=cut.loci,
            active_influence_roots=cut.active_influence_roots,
        )
        != cut.cut_root
    ):
        errors.add("cut_root")
    if cut.active_influence_roots != subject.active_influence_roots:
        errors.add("influence")
    if len(cut.loci) != len(subject.loci):
        return tuple(sorted(errors | {"locus_population"}))
    governing: dict[str, tuple[LocusOutcome, str, IRNode | None]] = {}
    for row, source in zip(cut.loci, subject.loci, strict=True):
        expected_row = _check_locus(source, request.instant)
        if row != expected_row:
            errors.add("locus_decision")
        if expected_row.state_locus is not None and expected_row.outcome in (
            LocusOutcome.SELECTED_VERSION,
            LocusOutcome.RETAIN_BASE_STATE,
        ):
            chosen = [
                c
                for c, d in zip(source.candidates, expected_row.candidates, strict=True)
                if d.disposition is CandidateDisposition.ELIGIBLE_SELECTED
            ]
            governing[expected_row.state_locus] = (
                expected_row.outcome,
                chosen[0].version.effective,
                chosen[0].version.content,
            )
    unavailable = any(row.outcome is LocusOutcome.UNAVAILABLE for row in cut.loci)
    withheld = bool(cut.active_influence_roots) or any(
        row.outcome is LocusOutcome.WITHHELD_AMBIGUOUS for row in cut.loci
    )
    conflicts: list[tuple[str, str]] = []
    masked: set[str] = set()
    expected_relations: list[SnapshotRelation] = []
    for ancestor, (kind, effective, _content) in governing.items():
        if kind is not LocusOutcome.SELECTED_VERSION:
            continue
        for descendant, (_kind, descendant_effective, _c) in governing.items():
            if descendant != ancestor and _check_nested(descendant, ancestor):
                if descendant_effective < effective or (
                    _kind is LocusOutcome.RETAIN_BASE_STATE
                    and descendant_effective == effective
                ):
                    masked.add(descendant)
                    expected_relations.append(SnapshotRelation(
                        ancestor_locus=ancestor, descendant_locus=descendant,
                        kind=SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT,
                    ))
                else:
                    conflicts.append((ancestor, descendant))
    if unavailable:
        if type(outcome) is not MaterializationUnavailable or outcome.prerequisites != (
            SelectedLegalStatePrerequisite.LOCUS_UNAVAILABLE,
        ):
            errors.add("outcome")
        return tuple(sorted(errors))
    if any(row.outcome is LocusOutcome.VACANT for row in cut.loci):
        if type(outcome) is not MaterializationWithheld:
            errors.add("outcome")
        return tuple(sorted(errors))
    if withheld or conflicts:
        if type(outcome) is not MaterializationWithheld:
            errors.add("outcome")
        return tuple(sorted(errors))
    if type(outcome) is not MaterializationCompleted:
        # An assembled forest outside the V1 profile is the one remaining
        # non-positive arm; its value is checked by closure, not here.
        if type(outcome) is not MaterializationUnavailable or outcome.prerequisites != (
            SelectedLegalStatePrerequisite.ASSEMBLED_VALUE_NOT_CLOSED,
        ):
            errors.add("outcome")
        return tuple(sorted(errors))
    relations = outcome.relations
    expected_selected = tuple(sorted(k for k, v in governing.items() if v[0] is LocusOutcome.SELECTED_VERSION))
    expected_rows = tuple(sorted(expected_relations, key=lambda row: (row.ancestor_locus, row.descendant_locus)))
    if (
        type(relations) is not SnapshotRelationSet
        or relations.selected_loci != expected_selected
        or relations.relations != expected_rows
        or relations.relation_root != _relation_root(selected_loci=expected_selected, relations=expected_rows)
    ):
        errors.add("relations")
    expected_root = _expected_value_root(
        base.value,
        {locus: governing[locus][2] for locus in expected_selected if locus not in masked},
    )
    if outcome.value.value_root != expected_root:
        errors.add("value_root")
    if outcome.value.scope is not request.scope or outcome.value.state.work_reference != request.work_id:
        errors.add("value_domain")
    return tuple(sorted(errors))


class CheckedPermanentMaterializationRefusal(ValueError):
    """The checked permanent section could not supply a 0.4 reliance account."""


def _withheld_checked_materialization_account(
    *, work_id: str, as_of: str, refusal: ValueError,
) -> MaterializationAccount:
    return MaterializationAccount(
        materialization_status="materialized", statute_id=work_id, as_of=as_of, query_type="governing",
        residuals=(Residual(
            kind="unowned_violation", reason=MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
            scope=work_id, text=str(refusal), blocking=True,
        ),),
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CheckedPermanentCutAccount:
    """The account's subject and attempt, separate from value equality."""

    request: SelectedLegalStateRequest
    outcome: MaterializationCompleted
    account: MaterializationAccount


def _account_checked_permanent_cut(
    request: SelectedLegalStateRequest, outcome: MaterializationCompleted,
) -> _CheckedPermanentCutAccount:
    """Propose the compatibility summary; the completed result owns the full population."""
    masked = {row.descendant_locus for row in outcome.relations.relations}
    account = MaterializationAccount(
        materialization_status="materialized", statute_id=request.work_id, as_of=request.instant,
        query_type="governing",
        certificate=MaterializationCoverage(
            as_of=request.instant, query_type="governing",
            selected_address_count=sum(
                row.address.special is None and row.state_locus not in masked for row in outcome.cut.loci
            ),
        ),
    )
    return _CheckedPermanentCutAccount(request=request, outcome=outcome, account=account)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _VerifiedCheckedSectionMaterialization:
    account: MaterializationAccount
    selection: VersionSelectionResult
    value_disposition: Literal["equal_no_substitution"] = "equal_no_substitution"


def _verify_checked_permanent_cut_account(
    request: SelectedLegalStateRequest,
    outcome: MaterializationCompleted,
    *,
    candidate: _CheckedPermanentCutAccount,
) -> tuple[VerifiedParentReceivingSubject, set[str | None]]:
    """Verify coverage of the full admitted base and history, independently of any target.

    The certificate counts consumed body addresses only; title and masked rows
    still have checked outcomes. This receiver verifies frozen decisions, never selects.
    """
    if type(candidate) is not _CheckedPermanentCutAccount or candidate.request is not request or candidate.outcome is not outcome:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_account_custody")
    account = candidate.account
    base, history, subject = request.base, request.history, request.receiving_subject
    if (
        request.scope is not LegalStateScope.FULL_WORK or type(base) is not CheckedBaseLegalState
        or type(history) is not VerifiedTimelineCompilation or type(subject) is not VerifiedParentReceivingSubject
        or not subject.matches_history(history)
    ):
        raise CheckedPermanentMaterializationRefusal("checked_permanent_whole_work_prerequisite")
    try:
        CheckedBaseLegalState.__post_init__(base)
        AddressClosedLegalStateValue.__post_init__(outcome.value)
    except (TypeError, ValueError) as exc:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_base_or_assembled_value") from exc
    errors = _check_selected_legal_state_admitted(request, outcome)
    if errors:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_cut: " + ", ".join(errors))

    # The frozen legal decisions and influence account own blocking facts here.
    # Compile-time diagnostic attribution is run-local evidence, not eligibility.
    # Include candidates not yet active in this profile check.
    cut = outcome.cut
    if (
        cut.active_influence_roots or outcome.influence_discharges or outcome.influence_discharge_refusals
        or any(
            version.expires or version.applicability or version.content is None or version.variant_kind != "permanent"
            for timeline in subject.serving_timelines.values() for version in timeline.versions
        )
        or any(
            row.outcome not in (LocusOutcome.RETAIN_BASE_STATE, LocusOutcome.SELECTED_VERSION)
            or row.state_locus is None for row in cut.loci
        )
    ):
        raise CheckedPermanentMaterializationRefusal("checked_permanent_blocking_inputs")
    titles = [row for row in cut.loci if row.state_locus == TITLE_COMPARTMENT + ":"]
    if len(titles) != 1 or titles[0].outcome is not LocusOutcome.RETAIN_BASE_STATE or outcome.value.title != base.value.title:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_title")
    body_loci = {row.state_locus for row in cut.loci if row.address.special is None}
    if len(body_loci) != len(cut.loci) - 1 or any(
        locus is None or not locus.startswith(BODY_COMPARTMENT + ":") for locus in body_loci
    ):
        raise CheckedPermanentMaterializationRefusal("checked_permanent_body_population")
    consumed = body_loci - {relation.descendant_locus for relation in outcome.relations.relations}
    expected_account = MaterializationAccount(
        materialization_status="materialized", statute_id=request.work_id, as_of=request.instant,
        query_type="governing",
        certificate=MaterializationCoverage(
            as_of=request.instant, query_type="governing", selected_address_count=len(consumed),
        ),
    )
    if type(account) is not MaterializationAccount or account != expected_account:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_materialization_account")

    return subject, consumed


def _verify_checked_permanent_section_account(
    request: SelectedLegalStateRequest,
    outcome: MaterializationCompleted,
    *,
    address: LegalAddress,
    output: TimelineProducedVersionRow,
    section: IRNode,
    candidate: _CheckedPermanentCutAccount,
) -> _VerifiedCheckedSectionMaterialization:
    """Verify the exact winner and its assembled node for the 0.4 selected response."""
    subject, consumed = _verify_checked_permanent_cut_account(request, outcome, candidate=candidate)
    cut = outcome.cut
    rows = [row for row in cut.loci if row.address == address]
    if len(rows) != 1 or rows[0].state_locus not in consumed:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_target_locus")
    row = rows[0]
    selected = [c.output_occurrence_id for c in row.candidates if c.disposition is CandidateDisposition.ELIGIBLE_SELECTED]
    outputs = [
        member for member in subject.compiled.finish_bundle.produced_version_population.rows
        if member.output_key.key_root in selected
    ]
    if len(selected) != 1 or len(outputs) != 1 or outputs[0] is not output or output.address != address:
        raise CheckedPermanentMaterializationRefusal("checked_permanent_target_occurrence")
    index = index_address_closed_legal_value(outcome.value)
    version = output.final_version
    if (
        row.state_locus is None or index.node_by_locus.get(row.state_locus) is not section
        or version.content is None or version.content.to_jsonable_dict() != section.to_jsonable_dict()
    ):
        raise CheckedPermanentMaterializationRefusal("checked_permanent_target_value")
    return _VerifiedCheckedSectionMaterialization(
        account=candidate.account,
        selection=VersionSelectionResult(
            selection_status="selected", version=version,
            certificate=VersionSelectionCoverage(
                address=address, as_of=request.instant, query_type="governing", selected_rail="background",
                candidate_count=sum(
                    c.disposition in (CandidateDisposition.ELIGIBLE_SELECTED, CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION)
                    for c in row.candidates
                ),
                selected_effective=version.effective, selected_enacted=version.enacted,
            ),
        ),
    )


def check_selected_legal_state(
    request: SelectedLegalStateRequest,
    outcome: SelectedLegalStateOutcome,
    *,
    influence_adjudications: tuple[
        RequiredEffectInfluenceAdjudication, ...
    ] = (),
) -> tuple[str, ...]:
    """Check a non-parent request; parent carriers remain unavailable publicly."""

    if type(request) is not SelectedLegalStateRequest:
        raise TypeError("check requires a SelectedLegalStateRequest")
    if type(request.history) is VerifiedTimelineCompilation and request.history.parent_output_binding is not None:
        missing = selected_legal_state_prerequisites(request)
        expected = missing or (
            SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,
        )
        if (
            type(outcome) is not MaterializationUnavailable
            or outcome.prerequisites != expected
            or outcome.cut is not None
        ):
            return ("prerequisites",)
        return ()
    return _check_selected_legal_state_admitted(
        request,
        outcome,
        influence_adjudications=influence_adjudications,
    )


def _check_nested(locus: str, ancestor: str) -> bool:
    head, _, tail = ancestor.partition(":")
    other_head, _, other_tail = locus.partition(":")
    if head != other_head:
        return False
    if not tail:
        return bool(other_tail)
    return other_tail.split("/")[: len(tail.split("/"))] == tail.split("/") and other_tail != tail


def _check_locus(source: _SubjectLocus, instant: str) -> CutLocus:
    """Independent restatement of the first-profile locus relation."""

    if source.address.special is not None and source.state_locus is None and not source.crosswalk_reasons:
        return _cut_locus(
            source.address,
            None,
            LocusOutcome.OUTSIDE_QUERY_SCOPE,
            (),
            tuple(
                _cut_candidate(c.output_occurrence_id, CandidateDisposition.EXCLUDED_BY_QUERY_SCOPE, ())
                for c in source.candidates
            ),
        )
    active = [c for c in source.candidates if not c.version.effective > instant]
    blocked: dict[str, tuple[str, ...]] = {}
    for c in active:
        v = c.version
        snapshot = c.role in _SNAPSHOT_ROLES
        reasons = tuple(
            name
            for name, holds in (
                ("output_family", c.role not in _BASE_ROLES and not snapshot),
                ("enrichment", c.enriched),
                ("scoped_version", bool(v.applicability)),
                (
                    "negative_snapshot",
                    v.content is None
                    and not _exact_source_backed_permanent_repeal(
                        v, source.address
                    ),
                ),
                (
                    "snapshot_ownership",
                    snapshot
                    and not _exact_source_backed_permanent_repeal(
                        v, source.address
                    )
                    and v.snapshot_ownership != "complete_subtree",
                ),
                (
                    "source_branch",
                    snapshot
                    and v.source is not None
                    and branch_context_from_source(v.source) != DEFAULT_ENACTED_CONTEXT,
                ),
            )
            if holds
        )
        if reasons:
            blocked[c.output_occurrence_id] = reasons
    eligible = [c for c in active if c.output_occurrence_id not in blocked]
    top = max((c.version.effective for c in eligible), default=None)
    frontier = {c.output_occurrence_id for c in eligible if c.version.effective == top}
    candidate_rule_reasons: dict[str, tuple[str, ...]] = {}
    override = _committed_contribution_overrides_base(
        source,
        [c for c in eligible if c.version.effective == top],
    )
    if override is not None:
        winner, loser, rule_id = override
        frontier = {winner.output_occurrence_id}
        candidate_rule_reasons[winner.output_occurrence_id] = (rule_id,)
        candidate_rule_reasons[loser.output_occurrence_id] = (rule_id,)
    reasons = set(source.crosswalk_reasons)
    if blocked:
        reasons.add("unavailable_candidate")
    if not eligible:
        reasons.add("no_state_at_query_unproved")
    if len(frontier) > 1:
        reasons.add("equal_rank_frontier")
    outcome = LocusOutcome.UNAVAILABLE
    if eligible and len(frontier) > 1 and reasons == {"equal_rank_frontier"}:
        outcome = LocusOutcome.WITHHELD_AMBIGUOUS
    elif eligible and not reasons:
        (winner,) = (c for c in eligible if c.output_occurrence_id in frontier)
        content = winner.version.content
        if _exact_source_backed_permanent_repeal(
            winner.version, source.address
        ):
            outcome = LocusOutcome.VACANT
            reasons.add("exact_permanent_whole_node_repeal")
        elif winner.role in _BASE_ROLES:
            if source.base_title is not None:
                same = content is not None and content.text == source.base_title.text
            else:
                same = source.base_node is not None and content == source.base_node
            outcome = LocusOutcome.RETAIN_BASE_STATE if same else LocusOutcome.UNAVAILABLE
            if not same:
                reasons.add("history_base_mismatch")
        elif source.base_title is not None:
            reasons.add("title_amendment_family")
        else:
            outcome = LocusOutcome.SELECTED_VERSION
    decisions: list[CutCandidate] = []
    for c in source.candidates:
        if c.version.effective > instant:
            decisions.append(_cut_candidate(c.output_occurrence_id, CandidateDisposition.INACTIVE_BEFORE_QUERY, ()))
        elif c.output_occurrence_id in blocked:
            decisions.append(
                _cut_candidate(
                    c.output_occurrence_id, CandidateDisposition.UNAVAILABLE_FACT, blocked[c.output_occurrence_id]
                )
            )
        elif c.output_occurrence_id not in frontier:
            decisions.append(
                _cut_candidate(
                    c.output_occurrence_id,
                    CandidateDisposition.SUPERSEDED_BY_EXPLICIT_RELATION,
                    _candidate_rule_reasons(
                        candidate_rule_reasons, c.output_occurrence_id
                    ),
                )
            )
        elif len(frontier) > 1:
            decisions.append(_cut_candidate(c.output_occurrence_id, CandidateDisposition.WITHHELD_CONFLICT, ()))
        else:
            decisions.append(
                _cut_candidate(
                    c.output_occurrence_id,
                    CandidateDisposition.ELIGIBLE_SELECTED,
                    _candidate_rule_reasons(
                        candidate_rule_reasons, c.output_occurrence_id
                    ),
                )
            )
    return _cut_locus(source.address, source.state_locus, outcome, tuple(sorted(reasons)), tuple(decisions))


def _expected_value_root(
    base: AddressClosedLegalStateValue,
    installed: Mapping[str, IRNode | None],
    *,
    removed: frozenset[str] = frozenset(),
) -> str:
    """Check snapshots and removals by locus arithmetic, without assembling IR."""

    loci = [
        locus
        for locus in base.state.loci
        if not any(locus.locus_id == root or _check_nested(locus.locus_id, root) for root in installed)
    ]
    host = {locus.locus_id: locus for locus in base.state.loci}
    for root, snapshot in installed.items():
        if snapshot is None:
            raise ValueError("installed snapshot has no content")
        anchor = host[root]
        stack: list[tuple[str, IRNode, AddressClosedLocus | None]] = [(root, snapshot, anchor)]
        while stack:
            locus_id, node, replaced = stack.pop()
            if replaced is not None:
                parent, order = replaced.parent, replaced.sibling_order
            else:
                head, _, tail = locus_id.rpartition("/")
                if not head:
                    head, _, tail = locus_id.partition(":")
                    head += ":"
                parent, order = LocusParent(locus_id=head), _locus_index(tail)
            loci.append(
                AddressClosedLocus(
                    locus_id=locus_id,
                    compartment_id=anchor.compartment_id,
                    parent=parent,
                    sibling_order=order,
                    occurrence_reference="occurrence:" + locus_id,
                    content=(
                        AdmittedContentComponent(kind=AdmittedContentKind.TEXT, commitment=address_closed_legal_node_commitment(node)),
                    ),
                )
            )
            stack.extend(
                (address_closed_child_locus(locus_id, position), child, None)
                for position, child in enumerate(node.children)
            )
    if removed:
        # Removal changes state-local ordinals, never legal identity. Count
        # deleted siblings in the original coordinate frame at every depth.
        removed_steps = {
            locus: tuple(_locus_index(step) for step in locus.partition(":")[2].split("/"))
            for locus in removed
        }

        def rebase(locus_id: str) -> str:
            compartment, _, tail = locus_id.partition(":")
            if not tail:
                return locus_id
            steps = tuple(_locus_index(step) for step in tail.split("/"))
            rebased = tuple(
                step - sum(
                    other[-1] < step
                    and other[:-1] == steps[:depth]
                    for removed_locus, other in removed_steps.items()
                    if removed_locus.partition(":")[0] == compartment
                )
                for depth, step in enumerate(steps)
            )
            return compartment + ":" + "/".join(str(step) for step in rebased)

        survivors: list[AddressClosedLocus] = []
        for locus in loci:
            if any(locus.locus_id == root or _check_nested(locus.locus_id, root) for root in removed):
                continue
            locus_id = rebase(locus.locus_id)
            parent = locus.parent
            if type(parent) is LocusParent:
                parent = LocusParent(locus_id=rebase(parent.locus_id))
            tail = locus_id.partition(":")[2]
            survivors.append(AddressClosedLocus(
                locus_id=locus_id,
                compartment_id=locus.compartment_id,
                parent=parent,
                sibling_order=_locus_index(tail.rsplit("/", 1)[-1]) if tail else locus.sibling_order,
                occurrence_reference="occurrence:" + locus_id,
                content=locus.content,
            ))
        loci = survivors
    return address_closed_legal_value_root(
        scope=base.scope,
        work_reference=base.state.work_reference,
        expression_reference=base.state.expression_reference,
        loci=tuple(loci),
    )
