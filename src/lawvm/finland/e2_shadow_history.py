"""Private Finland E2 shadow history capture (observation only).

Captures dereferenceable Replace-family consequences at the sealed
transition/write boundary so timeline-index / PIT derivation can be tested as
field-preserving projection.  Non-durable.  Grants no portable permit, serving
cutover, public schema freeze, or Core promotion.  B remains serving.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, TypeGuard

from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.exact_replace_idempotence_check import (
    check_finland_exact_replace_live_witness,
    resolve_finland_exact_legal_path,
)
from lawvm.finland.structural_replace_transition import (
    FinlandStructuralReplaceTransitionContext,
    FinlandStructuralReplaceTransitionLiveWitness,
    FinlandStructuralReplaceTransitionOutcome,
    FinlandStructuralReplaceTransitionResult,
    TransitionApplied,
    TransitionBenignNoWrite,
    TransitionUnavailable,
)
from lawvm.finland.phase_local_admission import (
    FinlandReplaceAttemptAccount,
)
from lawvm.finland.structural_replace_transition_check import (
    check_finland_structural_replace_outcome_against_attempt,
)
from lawvm.substrate.roots import leaf_hash

_CONTENT_DOMAIN = "fi.e2_shadow_content_entry.v1"
_DELTA_DOMAIN = "fi.e2_shadow_index_delta.v1"
_WAVE_DOMAIN = "fi.e2_shadow_wave.v1"
_HISTORY_DOMAIN = "fi.e2_shadow_history.v1"
_BASE_SEED_DOMAIN = "fi.e2_shadow_base_seed.v1"
_ATTEMPT_DOMAIN = "fi.e2_shadow_attempt_disposition.v1"
_NON_INDEXED_DOMAIN = "fi.e2_shadow_non_indexed.v1"

FINLAND_E2_SHADOW_CAPTURE_RULE_ID = (
    "fi.e2_shadow_capture.exact_whole_section_replace.v1"
)


class FinlandE2IndexDisposition(Enum):
    """Index consequence kind for one sealed transition attempt."""

    EMIT_VERSION = "emit_version"
    EMIT_TOMBSTONE = "emit_tombstone"
    NON_INDEXED = "non_indexed"


class FinlandE2AttemptDisposition(Enum):
    """Terminal disposition retained for attempt conservation."""

    APPLIED = "applied"
    NO_WRITE = "no_write"
    REJECTED = "rejected"
    UNAVAILABLE = "unavailable"


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(path: tuple[tuple[str, str], ...] | None) -> list[list[str]] | None:
    if path is None:
        return None
    return [list(step) for step in path]


def _is_positive_transition_result(
    value: FinlandStructuralReplaceTransitionResult,
) -> TypeGuard[TransitionApplied | TransitionBenignNoWrite]:
    """Narrow only after exact positive-species admission."""

    return type(value) in {TransitionApplied, TransitionBenignNoWrite}


def _detach_node_content(node: IRNode) -> tuple[str, IRNode]:
    """Retain one immutable typed IR node under a content ref."""

    if type(node) is not IRNode:
        raise TypeError("content node must be exactly IRNode")
    snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=node)
    detached = snapshot.to_ir_node()
    content_ref = leaf_hash(
        _CONTENT_DOMAIN,
        {
            "snapshot_root": snapshot.snapshot_root,
            "node_count": snapshot.node_count,
            "rule_id": FINLAND_E2_SHADOW_CAPTURE_RULE_ID,
        },
    )
    return content_ref, detached


@dataclass(frozen=True, slots=True)
class FinlandE2ContentEntry:
    """Dereferenceable typed content retained for one content ref."""

    content_ref: str
    content: IRNode
    state_profile: str
    content_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.content_ref, "content_ref")
        if type(self.content) is not IRNode:
            raise TypeError("content must be exactly IRNode")
        if type(self.state_profile) is not str or not self.state_profile:
            raise ValueError("state_profile must be non-empty text")
        object.__setattr__(
            self,
            "content_root",
            leaf_hash(
                _CONTENT_DOMAIN,
                {
                    "content_ref": self.content_ref,
                    "state_profile": self.state_profile,
                    "kind": self.content.kind.value,
                    "label": self.content.label,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2IndexDelta:
    """Exact index delta observed at the sealed transition write boundary."""

    consequence_identity: str
    wave_ordinal: int
    attempt_order: int
    label: str
    outcome_root: str
    address_path: tuple[tuple[str, str], ...]
    before_content_ref: str | None
    after_content_ref: str | None
    before_state_root: str
    after_state_root: str
    index_disposition: FinlandE2IndexDisposition
    effective: str | None
    enacted: str | None
    expires: str | None
    source_statute_id: str | None
    operation_sequence: int | None
    member_identity: str
    delta_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.consequence_identity, "consequence_identity")
        _require_hash(self.outcome_root, "outcome_root")
        _require_hash(self.before_state_root, "before_state_root")
        _require_hash(self.after_state_root, "after_state_root")
        _require_hash(self.member_identity, "member_identity")
        if self.before_content_ref is not None:
            _require_hash(self.before_content_ref, "before_content_ref")
        if self.after_content_ref is not None:
            _require_hash(self.after_content_ref, "after_content_ref")
        if type(self.wave_ordinal) is not int or self.wave_ordinal < 0:
            raise TypeError("wave_ordinal must be a non-negative int")
        if type(self.attempt_order) is not int or self.attempt_order < 0:
            raise TypeError("attempt_order must be a non-negative int")
        if type(self.label) is not str or not self.label:
            raise ValueError("label must be non-empty")
        if type(self.address_path) is not tuple or not self.address_path:
            raise ValueError("address_path must be a non-empty path tuple")
        if type(self.index_disposition) is not FinlandE2IndexDisposition:
            raise TypeError("index_disposition must be exactly typed")
        object.__setattr__(
            self,
            "delta_root",
            leaf_hash(
                _DELTA_DOMAIN,
                {
                    "consequence_identity": self.consequence_identity,
                    "wave_ordinal": self.wave_ordinal,
                    "attempt_order": self.attempt_order,
                    "label": self.label,
                    "outcome_root": self.outcome_root,
                    "address_path": _path_json(self.address_path),
                    "before_content_ref": self.before_content_ref,
                    "after_content_ref": self.after_content_ref,
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "index_disposition": self.index_disposition.value,
                    "effective": self.effective,
                    "enacted": self.enacted,
                    "expires": self.expires,
                    "source_statute_id": self.source_statute_id,
                    "operation_sequence": self.operation_sequence,
                    "member_identity": self.member_identity,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2NonIndexedConsequence:
    """Transition consequence deliberately excluded from timeline rows."""

    consequence_identity: str
    reason_code: str
    owning_plane: str
    detail: str
    consequence_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.consequence_identity, "consequence_identity")
        if type(self.reason_code) is not str or not self.reason_code:
            raise ValueError("reason_code must be non-empty")
        if type(self.owning_plane) is not str or not self.owning_plane:
            raise ValueError("owning_plane must be non-empty")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("detail must be non-empty text of at most 400 characters")
        object.__setattr__(
            self,
            "consequence_root",
            leaf_hash(
                _NON_INDEXED_DOMAIN,
                {
                    "consequence_identity": self.consequence_identity,
                    "reason_code": self.reason_code,
                    "owning_plane": self.owning_plane,
                    "detail": self.detail,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2AttemptRecord:
    """One attempted member disposition for attempt conservation."""

    attempt_order: int
    label: str
    member_identity: str
    outcome_root: str
    disposition: FinlandE2AttemptDisposition
    detail: str
    attempt_record_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.outcome_root, "outcome_root")
        if type(self.disposition) is not FinlandE2AttemptDisposition:
            raise TypeError("disposition must be exactly typed")
        object.__setattr__(
            self,
            "attempt_record_root",
            leaf_hash(
                _ATTEMPT_DOMAIN,
                {
                    "attempt_order": self.attempt_order,
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "outcome_root": self.outcome_root,
                    "disposition": self.disposition.value,
                    "detail": self.detail,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2ShadowWave:
    """One ordered shadow wave sealed at the transition/write boundary."""

    wave_ordinal: int
    predecessor_wave_commitment: str | None
    before_state_root: str
    after_state_root: str
    attempt_records: tuple[FinlandE2AttemptRecord, ...]
    index_deltas: tuple[FinlandE2IndexDelta, ...]
    non_indexed: tuple[FinlandE2NonIndexedConsequence, ...]
    wave_commitment: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.before_state_root, "before_state_root")
        _require_hash(self.after_state_root, "after_state_root")
        if self.predecessor_wave_commitment is not None:
            _require_hash(self.predecessor_wave_commitment, "predecessor_wave_commitment")
        object.__setattr__(
            self,
            "wave_commitment",
            leaf_hash(
                _WAVE_DOMAIN,
                {
                    "wave_ordinal": self.wave_ordinal,
                    "predecessor_wave_commitment": self.predecessor_wave_commitment,
                    "before_state_root": self.before_state_root,
                    "after_state_root": self.after_state_root,
                    "attempt_record_roots": [
                        record.attempt_record_root for record in self.attempt_records
                    ],
                    "delta_roots": [delta.delta_root for delta in self.index_deltas],
                    "non_indexed_roots": [
                        item.consequence_root for item in self.non_indexed
                    ],
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2BaseSeed:
    """Explicit base-enacted seed (not a synthetic first operation)."""

    affected_work_id: str
    base_state_root: str
    base_content_refs: tuple[str, ...]
    base_seed_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.base_state_root, "base_state_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty")
        for ref in self.base_content_refs:
            _require_hash(ref, "base_content_ref")
        object.__setattr__(
            self,
            "base_seed_root",
            leaf_hash(
                _BASE_SEED_DOMAIN,
                {
                    "affected_work_id": self.affected_work_id,
                    "base_state_root": self.base_state_root,
                    "base_content_refs": list(self.base_content_refs),
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2ShadowHistory:
    """Private non-durable E2 shadow history for one closed Replace slice."""

    affecting_work_id: str
    affected_work_id: str
    subject_labels: tuple[str, ...]
    sealed_population_root: str
    member_effect_population_root: str
    base_seed: FinlandE2BaseSeed
    waves: tuple[FinlandE2ShadowWave, ...]
    content_entries: tuple[FinlandE2ContentEntry, ...]
    content_retention_root: str = field(init=False)
    history_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_hash(self.sealed_population_root, "sealed_population_root")
        _require_hash(self.member_effect_population_root, "member_effect_population_root")
        if type(self.subject_labels) is not tuple or not self.subject_labels:
            raise ValueError("subject_labels must be a non-empty tuple")
        content_root = leaf_hash(
            "fi.e2_shadow_content_retention.v1",
            {
                "content_refs": [entry.content_ref for entry in self.content_entries],
                "content_roots": [entry.content_root for entry in self.content_entries],
            },
        )
        object.__setattr__(self, "content_retention_root", content_root)
        object.__setattr__(
            self,
            "history_root",
            leaf_hash(
                _HISTORY_DOMAIN,
                {
                    "affecting_work_id": self.affecting_work_id,
                    "affected_work_id": self.affected_work_id,
                    "subject_labels": list(self.subject_labels),
                    "sealed_population_root": self.sealed_population_root,
                    "member_effect_population_root": self.member_effect_population_root,
                    "base_seed_root": self.base_seed.base_seed_root,
                    "wave_commitments": [wave.wave_commitment for wave in self.waves],
                    "content_retention_root": content_root,
                    "rule_id": FINLAND_E2_SHADOW_CAPTURE_RULE_ID,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2CommittedTemporalCoordinate:
    """Bounded enrichment: temporal facts from a legitimate upstream owner.

    Constructed by the harness from a typed temporal-authority commitment —
    never scraped by the projector from source/oracle/findings.
    """

    effective: str
    enacted: str
    source_statute_id: str
    authority_rule_id: str
    coordinate_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.effective) is not str or len(self.effective) != 10:
            raise ValueError("effective must be YYYY-MM-DD")
        if type(self.enacted) is not str or len(self.enacted) != 10:
            raise ValueError("enacted must be YYYY-MM-DD")
        if type(self.source_statute_id) is not str or not self.source_statute_id:
            raise ValueError("source_statute_id must be non-empty")
        if type(self.authority_rule_id) is not str or not self.authority_rule_id:
            raise ValueError("authority_rule_id must be non-empty")
        object.__setattr__(
            self,
            "coordinate_root",
            leaf_hash(
                "fi.e2_committed_temporal_coordinate.v1",
                {
                    "effective": self.effective,
                    "enacted": self.enacted,
                    "source_statute_id": self.source_statute_id,
                    "authority_rule_id": self.authority_rule_id,
                },
            ),
        )


@dataclass
class FinlandE2CaptureBuffer:
    """Mutable observation buffer filled during sealed transition writes."""

    affecting_work_id: str
    affected_work_id: str
    subject_labels: tuple[str, ...]
    member_effect_population: FinlandAmendmentMemberEffectPopulation
    member_effect_population_root: str
    transition_context: FinlandStructuralReplaceTransitionContext
    next_expected_before_state_root: str
    next_expected_state_revision: int
    base_state_root: str
    content_by_ref: dict[str, FinlandE2ContentEntry]
    base_content_refs: list[str]
    attempt_records: list[FinlandE2AttemptRecord]
    index_deltas: list[FinlandE2IndexDelta]
    non_indexed: list[FinlandE2NonIndexedConsequence]
    wave_before_root: str | None = None
    wave_after_root: str | None = None
    temporal: FinlandE2CommittedTemporalCoordinate | None = None


def _attempt_disposition_for(
    result: FinlandStructuralReplaceTransitionResult,
) -> FinlandE2AttemptDisposition:
    if type(result) is TransitionApplied:
        return FinlandE2AttemptDisposition.APPLIED
    if type(result) is TransitionBenignNoWrite:
        return FinlandE2AttemptDisposition.NO_WRITE
    if type(result) is TransitionUnavailable:
        return FinlandE2AttemptDisposition.UNAVAILABLE
    return FinlandE2AttemptDisposition.REJECTED


def record_finland_e2_base_seed_content(
    buffer: FinlandE2CaptureBuffer,
    *,
    base_ir: IRNode,
    address_path: tuple[tuple[str, str], ...],
) -> None:
    """Retain base section content for the claimed subject address."""

    node = resolve_finland_exact_legal_path(base_ir, address_path)
    content_ref, detached = _detach_node_content(node)
    if content_ref not in buffer.content_by_ref:
        buffer.content_by_ref[content_ref] = FinlandE2ContentEntry(
            content_ref=content_ref,
            content=detached,
            state_profile="base_seed",
        )
        buffer.base_content_refs.append(content_ref)


def record_finland_e2_transition_capture(
    buffer: FinlandE2CaptureBuffer,
    *,
    member: FinlandAmendmentMemberEffect,
    result: FinlandStructuralReplaceTransitionResult,
    outcome: FinlandStructuralReplaceTransitionOutcome,
    attempt: FinlandReplaceAttemptAccount,
    before_tree: IRNode | None,
    after_tree: IRNode | None,
    live_witness: FinlandStructuralReplaceTransitionLiveWitness | None = None,
    wave_ordinal: int = 0,
) -> None:
    """Record one sealed outcome's typed consequences into the E2 buffer.

    Called at the real write boundary immediately after structural seal facts
    are known.  Does not mutate serving state.
    """

    if type(buffer) is not FinlandE2CaptureBuffer:
        raise TypeError("E2 capture requires the exact mutable capture buffer")
    if type(buffer.transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError("E2 capture requires the exact transition context")
    if type(buffer.member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError("E2 capture requires the exact member-effect population")
    _ = check_finland_amendment_member_effect_population(
        buffer.member_effect_population
    )
    if (
        buffer.member_effect_population.population_root
        != buffer.member_effect_population_root
    ):
        raise ValueError("E2 member-effect population root does not join buffer")
    if (
        buffer.member_effect_population.request.affected_work_id
        != buffer.affected_work_id
    ):
        raise ValueError("E2 member-effect population work id does not join buffer")
    if outcome.attempt_order >= len(buffer.member_effect_population.members):
        raise ValueError("E2 outcome order exceeds member-effect population")
    if member != buffer.member_effect_population.members[outcome.attempt_order]:
        raise ValueError("E2 member does not join the checked member-effect population")
    if outcome.attempt_order != len(buffer.attempt_records):
        raise ValueError("E2 transition sequence order is not contiguous")
    if result.outcome != outcome:
        raise ValueError("E2 result does not join transition outcome")
    if outcome.before_state_root != buffer.next_expected_before_state_root:
        raise ValueError("E2 outcome prestate does not join checked sequence")
    if outcome.state_revision != buffer.next_expected_state_revision:
        raise ValueError("E2 outcome revision does not join checked sequence")
    next_before_root = (
        outcome.after_state_root
        if type(result) is TransitionApplied
        else outcome.before_state_root
    )
    next_revision = buffer.next_expected_state_revision + (
        1 if type(result) is TransitionApplied else 0
    )
    _ = check_finland_structural_replace_outcome_against_attempt(
        member=member,
        outcome=outcome,
        attempt=attempt,
        affected_work_id=buffer.affected_work_id,
        live_witness=live_witness,
    )

    attempt_disp = _attempt_disposition_for(result)
    attempt_record = FinlandE2AttemptRecord(
        attempt_order=outcome.attempt_order,
        label=outcome.label,
        member_identity=outcome.member_identity,
        outcome_root=outcome.outcome_root,
        disposition=attempt_disp,
        detail=outcome.detail[:400],
    )

    consequence_identity = leaf_hash(
        "fi.e2_shadow_consequence_identity.v1",
        {
            "outcome_root": outcome.outcome_root,
            "member_identity": outcome.member_identity,
            "attempt_order": outcome.attempt_order,
        },
    )

    if type(result) not in {TransitionApplied, TransitionBenignNoWrite}:
        non_indexed = FinlandE2NonIndexedConsequence(
            consequence_identity=consequence_identity,
            reason_code=f"terminal_{type(result).__name__}",
            owning_plane="evidence",
            detail=outcome.detail[:400],
        )
        index_delta = FinlandE2IndexDelta(
            consequence_identity=consequence_identity,
            wave_ordinal=wave_ordinal,
            attempt_order=outcome.attempt_order,
            label=outcome.label,
            outcome_root=outcome.outcome_root,
            address_path=outcome.declared_target_path,
            before_content_ref=None,
            after_content_ref=None,
            before_state_root=outcome.before_state_root,
            after_state_root=outcome.after_state_root,
            index_disposition=FinlandE2IndexDisposition.NON_INDEXED,
            effective=None if buffer.temporal is None else buffer.temporal.effective,
            enacted=None if buffer.temporal is None else buffer.temporal.enacted,
            expires=None,
            source_statute_id=(
                None if buffer.temporal is None else buffer.temporal.source_statute_id
            ),
            operation_sequence=outcome.attempt_order,
            member_identity=outcome.member_identity,
        )
        if buffer.wave_before_root is None:
            buffer.wave_before_root = outcome.before_state_root
        buffer.wave_after_root = outcome.after_state_root
        buffer.attempt_records.append(attempt_record)
        buffer.non_indexed.append(non_indexed)
        buffer.index_deltas.append(index_delta)
        buffer.next_expected_before_state_root = next_before_root
        buffer.next_expected_state_revision = next_revision
        return

    if not _is_positive_transition_result(result):
        raise TypeError("foldable E2 transition has an unknown result species")
    before_node, after_node = check_finland_exact_replace_live_witness(
        subject=outcome.subject,
        member=member,
        result=result,
        before_tree=before_tree,
        after_tree=after_tree,
        live_witness=live_witness,
    )
    if live_witness is None:
        raise ValueError("E2 foldable outcome has no live witness")
    path = live_witness.canonical_legal_path
    declared_target = tuple(outcome.subject.target.address.path)
    selected = attempt.binding.selected_candidate
    if (
        selected is None
        or selected.resolved_path != declared_target
        or selected.declared_target_path != declared_target
        or attempt.binding.declared_target_path != declared_target
        or outcome.declared_target_path != declared_target
        or outcome.resolved_target_path != declared_target
        or path != declared_target
    ):
        raise ValueError(
            "E2 selected canonical address does not equal declared target"
        )
    before_tree = live_witness.before_snapshot.to_ir_node()
    after_tree = live_witness.after_snapshot.to_ir_node()
    before_ref: str | None = None
    after_ref: str | None = None
    before_ref, before_detached = _detach_node_content(before_node)
    buffer.content_by_ref[before_ref] = FinlandE2ContentEntry(
        content_ref=before_ref,
        content=before_detached,
        state_profile="before_section",
    )
    after_ref, after_detached = _detach_node_content(after_node)
    buffer.content_by_ref[after_ref] = FinlandE2ContentEntry(
        content_ref=after_ref,
        content=after_detached,
        state_profile="after_section",
    )

    if type(result) is TransitionBenignNoWrite:
        buffer.non_indexed.append(
            FinlandE2NonIndexedConsequence(
                consequence_identity=consequence_identity,
                reason_code="benign_no_write",
                owning_plane="legal_state",
                detail="admitted Replace is benign idempotent; no version emit",
            )
        )
        index_disposition = FinlandE2IndexDisposition.NON_INDEXED
    else:
        index_disposition = FinlandE2IndexDisposition.EMIT_VERSION

    buffer.index_deltas.append(
        FinlandE2IndexDelta(
            consequence_identity=consequence_identity,
            wave_ordinal=wave_ordinal,
            attempt_order=outcome.attempt_order,
            label=outcome.label,
            outcome_root=outcome.outcome_root,
            address_path=path,
            before_content_ref=before_ref,
            after_content_ref=after_ref,
            before_state_root=outcome.before_state_root,
            after_state_root=outcome.after_state_root,
            index_disposition=index_disposition,
            effective=None if buffer.temporal is None else buffer.temporal.effective,
            enacted=None if buffer.temporal is None else buffer.temporal.enacted,
            expires=None,
            source_statute_id=(
                None if buffer.temporal is None else buffer.temporal.source_statute_id
            ),
            operation_sequence=outcome.attempt_order,
            member_identity=outcome.member_identity,
        )
    )
    if buffer.wave_before_root is None:
        buffer.wave_before_root = outcome.before_state_root
    buffer.wave_after_root = outcome.after_state_root
    buffer.attempt_records.append(attempt_record)
    buffer.next_expected_before_state_root = next_before_root
    buffer.next_expected_state_revision = next_revision


def seal_finland_e2_shadow_history(
    buffer: FinlandE2CaptureBuffer,
    *,
    sealed_population_root: str,
) -> FinlandE2ShadowHistory:
    """Freeze the capture buffer into a private non-durable shadow history."""

    if buffer.wave_before_root is None or buffer.wave_after_root is None:
        raise ValueError("E2 capture buffer has no wave state roots")
    wave = FinlandE2ShadowWave(
        wave_ordinal=0,
        predecessor_wave_commitment=None,
        before_state_root=buffer.wave_before_root,
        after_state_root=buffer.wave_after_root,
        attempt_records=tuple(buffer.attempt_records),
        index_deltas=tuple(buffer.index_deltas),
        non_indexed=tuple(buffer.non_indexed),
    )
    base_seed = FinlandE2BaseSeed(
        affected_work_id=buffer.affected_work_id,
        base_state_root=buffer.base_state_root,
        base_content_refs=tuple(buffer.base_content_refs),
    )
    return FinlandE2ShadowHistory(
        affecting_work_id=buffer.affecting_work_id,
        affected_work_id=buffer.affected_work_id,
        subject_labels=buffer.subject_labels,
        sealed_population_root=sealed_population_root,
        member_effect_population_root=buffer.member_effect_population_root,
        base_seed=base_seed,
        waves=(wave,),
        content_entries=tuple(buffer.content_by_ref[ref] for ref in sorted(buffer.content_by_ref)),
    )


def enrich_finland_e2_shadow_temporal(
    history: FinlandE2ShadowHistory,
    temporal: FinlandE2CommittedTemporalCoordinate,
) -> FinlandE2ShadowHistory:
    """Bounded enrichment: fill missing temporal fields from a committed owner.

    Returns a new shadow history.  Does not invent temporal facts from
    source/oracle/fold.  Does not authorize serving cutover.
    """

    if type(history) is not FinlandE2ShadowHistory:
        raise TypeError("history must be exactly FinlandE2ShadowHistory")
    if type(temporal) is not FinlandE2CommittedTemporalCoordinate:
        raise TypeError("temporal must be exactly FinlandE2CommittedTemporalCoordinate")
    new_waves: list[FinlandE2ShadowWave] = []
    for wave in history.waves:
        new_deltas: list[FinlandE2IndexDelta] = []
        for delta in wave.index_deltas:
            new_deltas.append(
                FinlandE2IndexDelta(
                    consequence_identity=delta.consequence_identity,
                    wave_ordinal=delta.wave_ordinal,
                    attempt_order=delta.attempt_order,
                    label=delta.label,
                    outcome_root=delta.outcome_root,
                    address_path=delta.address_path,
                    before_content_ref=delta.before_content_ref,
                    after_content_ref=delta.after_content_ref,
                    before_state_root=delta.before_state_root,
                    after_state_root=delta.after_state_root,
                    index_disposition=delta.index_disposition,
                    effective=temporal.effective
                    if delta.effective is None
                    else delta.effective,
                    enacted=temporal.enacted if delta.enacted is None else delta.enacted,
                    expires=delta.expires,
                    source_statute_id=temporal.source_statute_id
                    if delta.source_statute_id is None
                    else delta.source_statute_id,
                    operation_sequence=delta.operation_sequence,
                    member_identity=delta.member_identity,
                )
            )
        new_waves.append(
            FinlandE2ShadowWave(
                wave_ordinal=wave.wave_ordinal,
                predecessor_wave_commitment=wave.predecessor_wave_commitment,
                before_state_root=wave.before_state_root,
                after_state_root=wave.after_state_root,
                attempt_records=wave.attempt_records,
                index_deltas=tuple(new_deltas),
                non_indexed=wave.non_indexed,
            )
        )
    return FinlandE2ShadowHistory(
        affecting_work_id=history.affecting_work_id,
        affected_work_id=history.affected_work_id,
        subject_labels=history.subject_labels,
        sealed_population_root=history.sealed_population_root,
        member_effect_population_root=history.member_effect_population_root,
        base_seed=history.base_seed,
        waves=tuple(new_waves),
        content_entries=history.content_entries,
    )


def begin_finland_e2_capture_buffer(
    *,
    member_effect_population: FinlandAmendmentMemberEffectPopulation,
    base_ir: IRNode,
    transition_context: FinlandStructuralReplaceTransitionContext,
    temporal: FinlandE2CommittedTemporalCoordinate | None = None,
) -> FinlandE2CaptureBuffer:
    """Open a capture buffer keyed to one member-effect population + base IR."""

    if type(member_effect_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "member_effect_population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    _ = check_finland_amendment_member_effect_population(
        member_effect_population
    )
    if type(transition_context) is not FinlandStructuralReplaceTransitionContext:
        raise TypeError(
            "transition_context must be exactly FinlandStructuralReplaceTransitionContext"
        )
    try:
        base_root = ImmutableIRStateSnapshot(exclusively_owned_root=base_ir).snapshot_root
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        raise ValueError(f"E2 base seed capture failed: {error}") from error
    if base_root != transition_context.before_state_root:
        raise ValueError("E2 base IR root does not join trusted transition context")
    labels = tuple(member.label for member in member_effect_population.members)
    buffer = FinlandE2CaptureBuffer(
        affecting_work_id=member_effect_population.request.affecting_work_id,
        affected_work_id=member_effect_population.request.affected_work_id,
        subject_labels=labels,
        member_effect_population=member_effect_population,
        member_effect_population_root=member_effect_population.population_root,
        transition_context=transition_context,
        next_expected_before_state_root=transition_context.before_state_root,
        next_expected_state_revision=transition_context.initial_state_revision,
        base_state_root=base_root,
        content_by_ref={},
        base_content_refs=[],
        attempt_records=[],
        index_deltas=[],
        non_indexed=[],
        temporal=temporal,
    )
    return buffer
