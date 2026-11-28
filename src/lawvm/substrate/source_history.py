"""Append-only source history accounting (SM2--SM4).

This module is deliberately a source/evidence-plane owner.  It records which
immutable source observations and extracted readings were designated, how an
old/new unit population was accounted for, and what a source policy selected.
It does not parse source prose, mutate :mod:`lawvm.substrate.source`, or grant
legal/replay authority.

The carriers here are frozen because source history is append-only.  A new
observation, designation, availability fact, extraction revision, or correction
is a new event; no event carries a mutable ``current`` bit.
"""

from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import ClassVar, Final, TypeAlias

from lawvm.core.source_document.extraction import (
    SourceManifestation as AcquisitionSourceManifestation,
)
from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash, seq_root, set_root
from lawvm.substrate.source_acquisition_crosswalk import (
    SourceAcquisitionCrosswalk,
    build_source_acquisition_crosswalk,
)
from lawvm.substrate.source import (
    Availability,
    ExtractionCorrectionAssertion,
    KeeperCorrectionEvent,
    LegalEffect,
    OfficialCorrigendumEvent,
    SourceManifestation,
    SourceRecord,
    SourceUnit,
)

_HASH_PREFIX: Final[str] = "sha256:"
_HASH_LENGTH: Final[int] = 71


class SourceHistoryError(ValueError):
    """Base error for malformed source-account objects."""


class SourceHistoryProductionAdapterError(SourceHistoryError):
    """A production source-history crosswalk received an invalid carrier."""


class SourceDeltaError(SourceHistoryError):
    """A total old/new unit relation is malformed."""


class SourceEventKind(StrEnum):
    OBSERVATION = "manifestation_observation"
    MANIFESTATION_DESIGNATION = "manifestation_designation"
    UNIT_REVISION_DESIGNATION = "unit_revision_designation"
    AVAILABILITY = "availability"
    CORRECTION = "correction"


class DesignationAction(StrEnum):
    DESIGNATE = "designate"
    WITHDRAW = "withdraw"


class UnitDeltaRelation(StrEnum):
    EQUIVALENT = "equivalent"
    REPLACED = "replaced"
    INSERTED = "inserted"
    DELETED = "deleted"
    SPLIT = "split"
    MERGED = "merged"
    UNCLASSIFIED = "unclassified"


# Candidate/reference-model spelling retained as a compatibility alias.
CorrespondenceKind = UnitDeltaRelation


class SourcePolicyMode(StrEnum):
    PINNED = "pinned"
    LATEST_DESIGNATED = "latest_designated"
    LATEST = "latest"


PolicyMode = SourcePolicyMode


class SourceSelectionStatus(StrEnum):
    SELECTED = "selected"
    AMBIGUOUS = "ambiguous"
    BLOCKED = "blocked"
    UNCHECKABLE = "uncheckable"
    INVALID = "invalid"


SelectionStatus = SourceSelectionStatus


class SourceAvailabilityStatus(StrEnum):
    AVAILABLE = "available"
    MISSING_BYTES = "missing_bytes"
    UNKNOWN = "unknown"
    CONFLICTING = "conflicting"


class SourceHistoricalStatus(StrEnum):
    CHECKABLE = "checkable"
    UNCHECKABLE = "uncheckable"
    BLOCKED = "blocked"


HistoricalStatus = SourceHistoricalStatus


class SourceCurrentnessStatus(StrEnum):
    EXACT_CURRENT = "exact_current"
    MEMBERSHIP_EQUIVALENT_HISTORY_ADVANCED = "membership_equivalent_history_advanced"
    SUPERSEDED = "superseded"
    BLOCKED = "blocked"


class SourceDependencyDimension(StrEnum):
    """A source-plane fact that a derived artifact may depend on.

    These dimensions are deliberately source/evidence facts.  They do not
    describe a legal operation and changing one never grants replay authority;
    they only tell a revalidation planner which already-declared consumers need
    to be checked again.
    """

    DESIGNATION = "designation"
    MANIFESTATION = "manifestation"
    RAW_BYTES = "raw_bytes"
    MEDIA_TYPE = "media_type"
    LOCATOR = "locator"
    EXTRACTION_PROFILE = "extraction_profile"
    SOURCE_ANCHOR = "source_anchor"
    SEMANTIC_TEXT = "semantic_text"
    STRUCTURE = "structure"
    SEMANTIC_METADATA = "semantic_metadata"
    SOURCE_ROLE = "source_role"
    UNIT_POPULATION = "unit_population"
    LEGAL_EFFECT = "legal_effect"
    AVAILABILITY = "availability"


# Candidate/reference-model spelling retained for source-only adapters.
DependencyDimension = SourceDependencyDimension


class SourceDeltaStatus(StrEnum):
    EXACT = "exact"
    BLOCKED_UNCLASSIFIED = "blocked_unclassified"
    INVALID = "invalid"


DeltaStatus = SourceDeltaStatus


class SourceRecomputeClass(StrEnum):
    NONE = "none"
    PROOF_ONLY = "proof_only"
    REANCHOR = "reanchor"
    LEGAL_STATE = "legal_state"
    BLOCKED = "blocked"


RecomputeClass = SourceRecomputeClass


class SourceArtifactStage(StrEnum):
    SOURCE_ACCOUNT = "source_account"
    EXTRACTION = "extraction"
    SURFACE = "surface"
    RESOLUTION = "resolution"
    OPERATION = "operation"
    TRANSITION = "transition"
    SELECTION = "selection"
    PROJECTION = "projection"
    ATTESTATION_COVERAGE = "certificate"


ArtifactStage = SourceArtifactStage


class SourceRebuildAction(StrEnum):
    RETAIN = "retain"
    REROOT_PROOF = "reroot_proof"
    REEXTRACT = "reextract"
    REANCHOR = "reanchor"
    REPARSE = "reparse"
    RERESOLVE = "reresolve"
    RECOMPILE = "recompile"
    REREPLAY = "rereplay"
    RESELECT = "reselect"
    REPROJECT = "reproject"
    RECHECK = "recheck"
    BLOCKED = "blocked"


RebuildAction = SourceRebuildAction


class SourceResidualCode(StrEnum):
    NON_DENSE_SEQUENCE = "source_account_non_dense_sequence"
    DUPLICATE_SEQUENCE = "source_account_duplicate_sequence"
    UNKNOWN_EVENT_REFERENCE = "source_account_unknown_event_reference"
    WRONG_RECORD_REFERENCE = "source_account_wrong_record_reference"
    DUPLICATE_EVENT = "source_account_duplicate_event"
    CORRECTION_CYCLE = "source_account_correction_cycle"
    MISSING_PINNED_SELECTION = "source_policy_missing_pinned_selection"
    PINNED_UNIVERSE_MISMATCH = "source_policy_pinned_universe_mismatch"
    DESIGNATION_MISSING = "source_policy_designation_missing"
    CONFLICTING_DESIGNATION = "source_policy_conflicting_designation"
    CONFLICTING_AVAILABILITY = "source_policy_conflicting_availability"
    MISSING_BYTES = "source_policy_missing_bytes"
    UNKNOWN_AVAILABILITY = "source_policy_unknown_availability"
    DISALLOWED_REVISION = "source_policy_disallowed_revision"
    MISSING_DELTA = "source_policy_missing_delta_account"
    DUPLICATE_DELTA = "source_policy_duplicate_delta_account"
    UNCLASSIFIED_DELTA = "source_policy_unclassified_delta"
    DELTA_ENDPOINT_MISMATCH = "source_policy_delta_endpoint_mismatch"
    MISSING_CORRECTION = "source_policy_missing_correction_event"
    DUPLICATE_CORRECTION = "source_policy_duplicate_correction_event"
    CORRECTION_AFTER_HEAD = "source_policy_correction_after_head"
    INVALID_PINNED_REFERENCE = "source_policy_invalid_pinned_reference"
    INVALID_POLICY = "source_policy_invalid"
    EVENT_ID_MISMATCH = "source_account_event_id_mismatch"
    PAYLOAD_ROOT_MISMATCH = "source_account_payload_root_mismatch"
    HEAD_ROOT_MISMATCH = "source_account_head_root_mismatch"
    EVENT_ORDER = "source_account_event_order"
    PREDECESSOR_FORWARD = "source_account_predecessor_forward"
    PREDECESSOR_CYCLE = "source_account_predecessor_cycle"
    CONFLICTING_EVENT = "source_account_conflicting_event"
    AUTHORITY_FLAG = "source_account_authority_flag"
    CORRECTION_LINEAGE_BRANCH = "source_account_correction_lineage_branch"
    CORRECTION_KIND_INVALID = "source_correction_kind_invalid"
    CORRECTION_LEGAL_EFFECT_FORBIDDEN = "source_correction_legal_effect_forbidden"
    CORRECTION_INSTRUMENT_MISSING = "source_correction_instrument_missing"
    CORRECTION_REVIEW_MISSING = "source_correction_review_missing"
    CORRECTION_ENDPOINT_INVALID = "source_correction_endpoint_invalid"
    CORRECTION_RECORD_MISSING = "source_correction_record_missing"
    CORRECTION_EVENT_RECORD_MISMATCH = "source_correction_event_record_mismatch"
    CORRECTION_EVENT_ENDPOINT_MISMATCH = "source_correction_event_endpoint_mismatch"
    CORRECTION_EVENT_SEQUENCE_MISMATCH = "source_correction_event_sequence_mismatch"
    CORRECTION_EVENT_SEMANTIC_MISMATCH = "source_correction_event_semantic_mismatch"
    CORRIGENDUM_BINDING_EVENT_MISMATCH = "source_corrigendum_binding_event_mismatch"
    CORRIGENDUM_BINDING_DELTA_MISMATCH = "source_corrigendum_binding_delta_mismatch"
    CORRIGENDUM_BINDING_ACCOUNT_HEAD_MISMATCH = "source_corrigendum_binding_account_head_mismatch"
    CORRIGENDUM_BINDING_ACCOUNT_ROOT_MISMATCH = "source_corrigendum_binding_account_root_mismatch"
    CORRIGENDUM_BINDING_POPULATION_MISMATCH = "source_corrigendum_binding_population_mismatch"
    CORRIGENDUM_BINDING_EVIDENCE_MISSING = "source_corrigendum_binding_evidence_missing"
    CORRIGENDUM_BINDING_POLICY_MISMATCH = "source_corrigendum_binding_policy_mismatch"
    CORRIGENDUM_BINDING_PROTOCOL_MISMATCH = "source_corrigendum_binding_protocol_mismatch"
    SUPERSESSION_REFERENCE_MISSING = "source_manifestation_supersession_reference_missing"
    SUPERSESSION_RECORD_MISMATCH = "source_manifestation_supersession_record_mismatch"
    SUPERSESSION_SELF_REFERENCE = "source_manifestation_supersession_self_reference"
    BUNDLE_HEAD_MISMATCH = "source_bundle_head_mismatch"
    DEPENDENCY_UNKNOWN_COORDINATE = "source_dependency_unknown_coordinate"
    DEPENDENCY_UNKNOWN_ARTIFACT = "source_dependency_unknown_artifact"
    DEPENDENCY_CYCLE = "source_dependency_cycle"
    CURRENT_POLICY_MISMATCH = "source_policy_currentness_policy_mismatch"
    CURRENT_SELECTION_BLOCKED = "source_policy_current_selection_blocked"
    HISTORY_ADVANCED = "source_policy_history_advanced"
    MEMBERSHIP_SUPERSEDED = "source_policy_membership_superseded"
    WORK_BINDING_REVISION_UNKNOWN = "source_work_binding_revision_unknown"
    WORK_BINDING_ACCOUNT_HEAD_MISMATCH = "source_work_binding_account_head_mismatch"
    WORK_BINDING_ACCOUNT_ROOT_MISMATCH = "source_work_binding_account_root_mismatch"
    WORK_BINDING_SUPERSESSION_INVALID = "source_work_binding_supersession_invalid"
    WORK_BINDING_VERDICT_INVALID = "source_work_binding_verdict_invalid"
    SOURCE_USE_DECLARATION_MISMATCH = "source_use_declaration_mismatch"
    SOURCE_USE_ACCOUNT_HEAD_MISMATCH = "source_use_account_head_mismatch"
    SOURCE_USE_ACCOUNT_ROOT_MISMATCH = "source_use_account_root_mismatch"
    SOURCE_USE_REVISION_UNKNOWN = "source_use_revision_unknown"
    SOURCE_USE_COORDINATE_MISMATCH = "source_use_coordinate_mismatch"
    SOURCE_USE_MANIFESTATION_MISMATCH = "source_use_manifestation_mismatch"
    SOURCE_USE_OCCURRENCE_MISMATCH = "source_use_occurrence_mismatch"
    SOURCE_USE_OCCURRENCE_NOT_FIT = "source_use_occurrence_not_fit"
    SOURCE_USE_OCCURRENCE_STATUS_INVALID = "source_use_occurrence_status_invalid"
    SOURCE_USE_DUPLICATE_ID = "source_use_duplicate_id"
    SOURCE_USE_WORK_BINDING_UNRESOLVED = "source_use_work_binding_unresolved"
    SOURCE_USE_DECLARATION_UNRESOLVED = "source_use_declaration_unresolved"
    SOURCE_USE_ASSESSMENT_UNRESOLVED = "source_use_assessment_unresolved"
    SOURCE_USE_OCCURRENCE_UNRESOLVED = "source_use_occurrence_unresolved"
    SOURCE_USE_PLAN_MISMATCH = "source_use_plan_mismatch"
    SOURCE_USE_PLAN_MEMBERSHIP = "source_use_plan_membership"
    SOURCE_USE_REPETITION_CYCLE = "source_use_repetition_cycle"
    SOURCE_USE_REPETITION_CONTEXT_MISMATCH = "source_use_repetition_context_mismatch"
    SOURCE_USE_SUPERSESSION_UNRESOLVED = "source_use_supersession_unresolved"
    SOURCE_USE_SUPERSESSION_CYCLE = "source_use_supersession_cycle"
    SOURCE_USE_ASSESSMENT_NOT_CURRENT = "source_use_assessment_not_current"
    SOURCE_USE_DECLARATION_WITHOUT_DISPOSITION = "source_use_declaration_without_disposition"
    SOURCE_USE_MULTIPLICITY_INVALID = "source_use_multiplicity_invalid"
    EXTRACTION_REVIEW_CORRECTION_UNKNOWN = "extraction_review_correction_unknown"
    EXTRACTION_REVIEW_ASSERTION_MISMATCH = "extraction_review_assertion_mismatch"
    EXTRACTION_REVIEW_DELTA_UNKNOWN = "extraction_review_delta_unknown"
    EXTRACTION_REVIEW_DELTA_MISMATCH = "extraction_review_delta_mismatch"
    EXTRACTION_REVIEW_OLD_ROOT_MISMATCH = "extraction_review_old_root_mismatch"
    EXTRACTION_REVIEW_NEW_ROOT_MISMATCH = "extraction_review_new_root_mismatch"
    EXTRACTION_REVIEW_OLD_REVISION_MISMATCH = "extraction_review_old_revision_mismatch"
    EXTRACTION_REVIEW_NEW_REVISION_MISMATCH = "extraction_review_new_revision_mismatch"
    EXTRACTION_REVIEW_MANIFESTATION_MISMATCH = "extraction_review_manifestation_mismatch"
    EXTRACTION_REVIEW_INPUT_ROOT_MISMATCH = "extraction_review_input_root_mismatch"
    EXTRACTION_REVIEW_SUBJECT_ROOT_MISMATCH = "extraction_review_subject_root_mismatch"
    EXTRACTION_REVIEW_POLICY_MISMATCH = "extraction_review_policy_mismatch"
    EXTRACTION_REVIEW_RELATION_INVALID = "extraction_review_relation_invalid"
    EXTRACTION_REVIEW_SUBJECT_INVALIDATION = "extraction_review_subject_invalidation"


@dataclass(frozen=True, slots=True, match_args=False)
class SourceHistoryResidual:
    """A typed, retained source-history disagreement or blocking gap."""

    code: SourceResidualCode
    subject: str
    detail: str
    blocking: bool = True
    source_evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.code, SourceResidualCode):
            raise TypeError("code must be SourceResidualCode")
        if not self.subject or not self.subject.strip():
            raise ValueError("subject must be non-empty")
        if not self.detail or not self.detail.strip():
            raise ValueError("detail must be non-empty")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "blocking": self.blocking,
            "source_evidence_refs": list(self.source_evidence_refs),
        }

    @property
    def residual_id(self) -> str:
        return leaf_hash("source_history_residual", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class SourceEvidenceRef:
    """A source/evidence reference carried without interpreting raw text."""

    evidence_id: str
    kind: str = "source_witness"

    def __post_init__(self) -> None:
        _token(self.evidence_id, "evidence_id")
        _token(self.kind, "kind")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"evidence_id": self.evidence_id, "kind": self.kind}


def _token(value: str, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip() or any(
        char.isspace() for char in value
    ):
        raise ValueError(f"{field_name} must be non-empty token text")
    return value


def _text(value: str, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise ValueError(f"{field_name} must be non-empty stripped text")
    return nfc(value)


def _hash(value: str, field_name: str) -> str:
    _token(value, field_name)
    if not value.startswith(_HASH_PREFIX) or len(value) != _HASH_LENGTH:
        raise ValueError(f"{field_name} must be a sha256: identifier")
    try:
        int(value[len(_HASH_PREFIX) :], 16)
    except ValueError as exc:
        raise ValueError(f"{field_name} must contain hexadecimal digest text") from exc
    return value


def _sorted_unique(values: tuple[str, ...], field_name: str = "references") -> tuple[str, ...]:
    out = tuple(sorted(values))
    if any(type(value) is not str or not value.strip() for value in out):
        raise ValueError(f"{field_name} contains empty/non-string values")
    if len(out) != len(set(out)):
        raise ValueError(f"{field_name} contains duplicates")
    return out


def _event_seq(value: int) -> None:
    if type(value) is not int or value <= 0:
        raise ValueError("account_seq must be a positive integer")


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUnitCoordinate:
    """Stable source-local coordinate; it is independent of a revision.

    ``work_id`` and ``source_role`` are retained as legacy source
    classifications while the cross-frontend migration is in flight.  For a
    source-local row (one with topology/anchor witnesses) they are
    deliberately *not* part of :attr:`coordinate_id`: one source unit can be
    assessed against more than one work and a role reclassification must not
    duplicate or re-key the source occurrence.  Rows without those witnesses
    keep the old id explicitly under ``identity_mode == "legacy"`` and must
    publish a :class:`SourceCoordinateCrosswalk` before migration.  The exact
    work binding is owned by :class:`SourceWorkBindingAssessment` below.

    ``topology_path`` and ``source_anchor_hash`` are source-local witnesses.
    They are optional for old rows, but when present they are intrinsic to the
    coordinate and make duplicate labels under different containment
    distinguishable without consulting a work id or rendered text.
    """

    source_record_id: str
    work_id: str
    unit_kind: str
    unit_key: str
    source_role: str = "enacted"
    topology_path: tuple[str, ...] = ()
    source_anchor_hash: str | None = None
    schema: str = "lawvm.source_unit_coordinate.internal.v1"

    def __post_init__(self) -> None:
        _hash(self.source_record_id, "source_record_id")
        _token(self.work_id, "work_id")
        _token(self.unit_kind, "unit_kind")
        _text(self.unit_key, "unit_key")
        _token(self.source_role, "source_role")
        topology = tuple(self.topology_path)
        if any(type(value) is not str or not value.strip() for value in topology):
            raise ValueError("topology_path must contain non-empty text")
        object.__setattr__(self, "topology_path", topology)
        if self.source_anchor_hash is not None:
            _hash(self.source_anchor_hash, "source_anchor_hash")

    @property
    def source_local_key(self) -> str:
        """The source-local key; never a work or publication identifier."""

        return self.unit_key

    @property
    def source_local_topology(self) -> tuple[str, ...]:
        """The ordered source-local containment witness."""

        return self.topology_path

    def identity_body(self) -> dict[str, JsonValue]:
        """Return only facts that define the source-local coordinate.

        In particular, work binding and source role are absent.  Callers that
        need those propositions must use a typed assessment rather than
        silently letting a classification change re-key the coordinate.
        """

        return {
            "schema": self.schema,
            "source_record_id": self.source_record_id,
            "unit_kind": self.unit_kind,
            "unit_key": self.unit_key,
            "topology_path": list(self.topology_path),
            "source_anchor_hash": self.source_anchor_hash,
        }

    def legacy_identity_body(self) -> dict[str, JsonValue]:
        """Return the pre-X2 identity for an unmigrated source row.

        A row without a source-local topology/anchor cannot be safely
        re-keyed yet: doing so would silently invalidate retained account
        rows and downstream crosswalks.  Such rows remain explicitly marked
        ``legacy`` until their production consumer supplies the stronger
        source witness.  New rows with either witness use ``identity_body``.
        """

        return {
            "schema": self.schema,
            "source_record_id": self.source_record_id,
            "work_id": self.work_id,
            "unit_kind": self.unit_kind,
            "unit_key": self.unit_key,
            "source_role": self.source_role,
        }

    @property
    def identity_mode(self) -> str:
        """Whether this row has crossed the source-local identity seam."""

        return "source_local" if (self.topology_path or self.source_anchor_hash) else "legacy"

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self.identity_body(),
            "work_id": self.work_id,
            "source_role": self.source_role,
            "coordinate_id": self.coordinate_id,
            "canonical_coordinate_id": self.canonical_coordinate_id,
            "identity_mode": self.identity_mode,
        }

    @property
    def coordinate_id(self) -> str:
        if self.identity_mode == "legacy":
            return leaf_hash("source_unit_coordinate", self.legacy_identity_body())
        return self.canonical_coordinate_id

    @property
    def legacy_coordinate_id(self) -> str:
        """The pre-X2 id retained only for an explicit migration crosswalk."""

        return leaf_hash("source_unit_coordinate", self.legacy_identity_body())

    @property
    def canonical_coordinate_id(self) -> str:
        """The X2 source-local identity, independent of work/role fields."""

        return leaf_hash("source_unit_coordinate", self.identity_body())


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUnitRevision:
    """A versioned reading commitment; no raw prose is interpreted here."""

    coordinate_id: str
    manifestation_id: str
    extraction_profile_id: str
    semantic_text_hash: str
    structure_root: str
    semantic_metadata_root: str
    source_anchor_hash: str
    extraction_basis: str = "deterministic_extraction"
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_unit_revision.internal.v1"

    def __post_init__(self) -> None:
        _hash(self.coordinate_id, "coordinate_id")
        _hash(self.manifestation_id, "manifestation_id")
        _token(self.extraction_profile_id, "extraction_profile_id")
        _hash(self.semantic_text_hash, "semantic_text_hash")
        _hash(self.structure_root, "structure_root")
        _hash(self.semantic_metadata_root, "semantic_metadata_root")
        _hash(self.source_anchor_hash, "source_anchor_hash")
        _token(self.extraction_basis, "extraction_basis")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    def identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "coordinate_id": self.coordinate_id,
            "manifestation_id": self.manifestation_id,
            "extraction_profile_id": self.extraction_profile_id,
            "extraction_basis": self.extraction_basis,
            "semantic_text_hash": self.semantic_text_hash,
            "structure_root": self.structure_root,
            "semantic_metadata_root": self.semantic_metadata_root,
            "source_anchor_hash": self.source_anchor_hash,
        }

    @property
    def revision_id(self) -> str:
        return leaf_hash("source_unit_revision", self.identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self.identity_body(),
            "revision_id": self.revision_id,
            "source_evidence_refs": list(self.source_evidence_refs),
        }

    @classmethod
    def from_source_unit(
        cls,
        unit: SourceUnit,
        *,
        coordinate_id: str,
        manifestation_id: str,
        semantic_text_hash: str,
        structure_root: str,
        source_anchor_hash: str,
        extraction_basis: str = "deterministic_extraction",
    ) -> SourceUnitRevision:
        """Bind an existing substrate unit as evidence without parsing its text."""
        # Keep this adapter intentionally narrow: the caller supplies semantic
        # commitments produced by the owning extraction phase.
        return cls(
            coordinate_id=coordinate_id,
            manifestation_id=manifestation_id,
            extraction_profile_id=unit.extraction_profile,
            semantic_text_hash=semantic_text_hash,
            structure_root=structure_root,
            semantic_metadata_root=leaf_hash("source_unit_metadata", {}),
            source_anchor_hash=source_anchor_hash,
            extraction_basis=extraction_basis,
            source_evidence_refs=(unit.source_unit_id,),
        )


class SourceWorkBindingVerdict(StrEnum):
    """Closed assessment outcomes for one revision/work proposition."""

    BOUND = "bound"
    REJECTED = "rejected"
    UNRESOLVED = "unresolved"
    WITHDRAWN = "withdrawn"


class SourceCoordinateCrosswalkDisposition(StrEnum):
    """Closed outcomes for mapping a legacy coordinate into X2 identity."""

    MAPPED = "mapped"
    SPLIT = "split"
    MERGED = "merged"
    AMBIGUOUS = "ambiguous"
    UNMAPPABLE = "unmappable"
    COLLISION = "collision"


@dataclass(frozen=True, slots=True, match_args=False)
class SourceCoordinateCrosswalk:
    """Explicit old-id to source-local identity migration evidence.

    This record is evidence, not a rekeying command.  It lets a consumer
    migrate retained rows without treating the old coordinate id as a
    bijective identity or silently discarding collisions.
    """

    legacy_coordinate_id: str
    source_local_coordinate_id: str
    revision_ids: tuple[str, ...]
    assessment_ids: tuple[str, ...]
    disposition: SourceCoordinateCrosswalkDisposition
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_coordinate_crosswalk.internal.v1"

    def __post_init__(self) -> None:
        _hash(self.legacy_coordinate_id, "legacy_coordinate_id")
        _hash(self.source_local_coordinate_id, "source_local_coordinate_id")
        if type(self.revision_ids) is not tuple or any(
            type(value) is not str for value in self.revision_ids
        ):
            raise TypeError("revision_ids must be a tuple of text ids")
        for value in self.revision_ids:
            _hash(value, "revision_id")
        if type(self.assessment_ids) is not tuple or any(
            type(value) is not str for value in self.assessment_ids
        ):
            raise TypeError("assessment_ids must be a tuple of text ids")
        for value in self.assessment_ids:
            _hash(value, "assessment_id")
        if not isinstance(self.disposition, SourceCoordinateCrosswalkDisposition):
            raise TypeError("disposition must be SourceCoordinateCrosswalkDisposition")
        object.__setattr__(self, "revision_ids", _sorted_unique(self.revision_ids, "revision_ids"))
        object.__setattr__(self, "assessment_ids", _sorted_unique(self.assessment_ids, "assessment_ids"))
        object.__setattr__(
            self,
            "source_evidence_refs",
            _sorted_unique(self.source_evidence_refs, "source_evidence_refs"),
        )
        if self.disposition is SourceCoordinateCrosswalkDisposition.MAPPED and (
            self.legacy_coordinate_id == self.source_local_coordinate_id
            or not self.revision_ids
            or not self.assessment_ids
        ):
            raise ValueError("mapped crosswalks require distinct ids and exact revision/assessment links")

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "legacy_coordinate_id": self.legacy_coordinate_id,
            "source_local_coordinate_id": self.source_local_coordinate_id,
            "revision_ids": list(self.revision_ids),
            "assessment_ids": list(self.assessment_ids),
            "disposition": self.disposition.value,
            "source_evidence_refs": list(self.source_evidence_refs),
        }
        if include_id:
            body["crosswalk_id"] = self.crosswalk_id
        return body

    @property
    def crosswalk_id(self) -> str:
        return leaf_hash("source_coordinate_crosswalk", self.to_canonical_dict(include_id=False))


@dataclass(frozen=True, slots=True, match_args=False)
class SourceWorkBindingAssessment:
    """Versioned, non-authorizing binding of a revision to a candidate work.

    A source coordinate can participate in multiple assessments.  The
    assessment, rather than ``SourceUnitCoordinate.work_id`` or
    ``SourceUnitCoordinate.source_role``, owns the proposition that a
    revision is fit for one work.  Its account head/root fields pin the exact
    source population that was assessed; changing policy, evidence, or
    supersession creates a different assessment id.
    """

    revision_id: str
    candidate_work_id: str
    proposition: str
    source_account_head: int
    source_account_root: str
    policy_id: str
    protocol_id: str
    verdict: SourceWorkBindingVerdict
    recorded_at: str
    source_evidence_refs: tuple[str, ...] = ()
    supersedes_assessment_id: str | None = None
    schema: str = "lawvm.source_work_binding_assessment.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.revision_id, "revision_id")
        _token(self.candidate_work_id, "candidate_work_id")
        _token(self.proposition, "proposition")
        if type(self.source_account_head) is not int or self.source_account_head < 0:
            raise ValueError("source_account_head must be a non-negative integer")
        _hash(self.source_account_root, "source_account_root")
        _token(self.policy_id, "policy_id")
        _token(self.protocol_id, "protocol_id")
        if not isinstance(self.verdict, SourceWorkBindingVerdict):
            raise TypeError("verdict must be SourceWorkBindingVerdict")
        _text(self.recorded_at, "recorded_at")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))
        if self.supersedes_assessment_id is not None:
            _hash(self.supersedes_assessment_id, "supersedes_assessment_id")

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": self.schema,
            "revision_id": self.revision_id,
            "candidate_work_id": self.candidate_work_id,
            "proposition": self.proposition,
            "source_account_head": self.source_account_head,
            "source_account_root": self.source_account_root,
            "policy_id": self.policy_id,
            "protocol_id": self.protocol_id,
            "verdict": self.verdict.value,
            "recorded_at": self.recorded_at,
            "source_evidence_refs": list(self.source_evidence_refs),
            "supersedes_assessment_id": self.supersedes_assessment_id,
        }
        if include_id:
            body["assessment_id"] = self.assessment_id
        return body

    @property
    def assessment_id(self) -> str:
        return leaf_hash(
            "source_work_binding_assessment",
            self.to_canonical_dict(include_id=False),
        )


def check_source_work_binding_assessment(
    account: SourceAccount, assessment: SourceWorkBindingAssessment
) -> tuple[SourceHistoryResidual, ...]:
    """Check one binding against an exact source account without authorizing use."""

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if type(assessment) is not SourceWorkBindingAssessment:
        raise TypeError("assessment must be exactly SourceWorkBindingAssessment")
    residuals: list[SourceHistoryResidual] = []
    revision = account.revision_map.get(assessment.revision_id)
    if revision is None:
        residuals.append(
            _residual(
                SourceResidualCode.WORK_BINDING_REVISION_UNKNOWN,
                assessment.assessment_id,
                "binding assessment names a revision outside the retained source account",
                refs=(assessment.revision_id,),
            )
        )
    else:
        head = account.account_head
        if assessment.source_account_head != head.source_ledger_head:
            residuals.append(
                _residual(
                    SourceResidualCode.WORK_BINDING_ACCOUNT_HEAD_MISMATCH,
                    assessment.assessment_id,
                    "binding assessment was evaluated at a different source-account head",
                    refs=(str(assessment.source_account_head), str(head.source_ledger_head)),
                )
            )
        if assessment.source_account_root != head.source_account_root:
            residuals.append(
                _residual(
                    SourceResidualCode.WORK_BINDING_ACCOUNT_ROOT_MISMATCH,
                    assessment.assessment_id,
                    "binding assessment does not close over the supplied source-account root",
                    refs=(assessment.source_account_root, head.source_account_root),
                )
            )
    if assessment.supersedes_assessment_id == assessment.assessment_id:
        residuals.append(
            _residual(
                SourceResidualCode.WORK_BINDING_SUPERSESSION_INVALID,
                assessment.assessment_id,
                "binding assessment cannot supersede itself",
            )
        )
    return tuple(residuals)


@dataclass(frozen=True, slots=True, match_args=False)
class ManifestationObservationEvent:
    account_seq: int
    source_record_id: str
    manifestation_id: str
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_manifestation_observation_event.internal.v1"

    kind: Final[SourceEventKind] = SourceEventKind.OBSERVATION

    def __post_init__(self) -> None:
        _event_seq(self.account_seq)
        _hash(self.source_record_id, "source_record_id")
        _hash(self.manifestation_id, "manifestation_id")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    @property
    def event_id(self) -> str:
        return leaf_hash("source_manifestation_observation_event", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "kind": self.kind.value,
            "account_seq": self.account_seq,
            "source_record_id": self.source_record_id,
            "manifestation_id": self.manifestation_id,
            "source_evidence_refs": list(self.source_evidence_refs),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class ManifestationDesignationEvent:
    account_seq: int
    recorded_at: str
    authority_id: str
    source_record_id: str
    action: DesignationAction
    manifestation_id: str | None
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_manifestation_designation_event.internal.v1"

    kind: Final[SourceEventKind] = SourceEventKind.MANIFESTATION_DESIGNATION

    def __post_init__(self) -> None:
        _event_seq(self.account_seq)
        _text(self.recorded_at, "recorded_at")
        _token(self.authority_id, "authority_id")
        _hash(self.source_record_id, "source_record_id")
        if not isinstance(self.action, DesignationAction):
            raise TypeError("action must be DesignationAction")
        if self.action is DesignationAction.DESIGNATE:
            if self.manifestation_id is None:
                raise ValueError("designate requires manifestation_id")
            _hash(self.manifestation_id, "manifestation_id")
        elif self.manifestation_id is not None:
            raise ValueError("withdraw requires manifestation_id=None")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    @property
    def event_id(self) -> str:
        return leaf_hash("source_manifestation_designation_event", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "kind": self.kind.value,
            "account_seq": self.account_seq,
            "recorded_at": self.recorded_at,
            "authority_id": self.authority_id,
            "source_record_id": self.source_record_id,
            "action": self.action.value,
            "manifestation_id": self.manifestation_id,
            "source_evidence_refs": list(self.source_evidence_refs),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class UnitRevisionDesignationEvent:
    account_seq: int
    recorded_at: str
    authority_id: str
    coordinate_id: str
    action: DesignationAction
    revision_id: str | None
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_unit_revision_designation_event.internal.v1"

    kind: Final[SourceEventKind] = SourceEventKind.UNIT_REVISION_DESIGNATION

    def __post_init__(self) -> None:
        _event_seq(self.account_seq)
        _text(self.recorded_at, "recorded_at")
        _token(self.authority_id, "authority_id")
        _hash(self.coordinate_id, "coordinate_id")
        if not isinstance(self.action, DesignationAction):
            raise TypeError("action must be DesignationAction")
        if self.action is DesignationAction.DESIGNATE:
            if self.revision_id is None:
                raise ValueError("designate requires revision_id")
            _hash(self.revision_id, "revision_id")
        elif self.revision_id is not None:
            raise ValueError("withdraw requires revision_id=None")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    @property
    def event_id(self) -> str:
        return leaf_hash("source_unit_revision_designation_event", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "kind": self.kind.value,
            "account_seq": self.account_seq,
            "recorded_at": self.recorded_at,
            "authority_id": self.authority_id,
            "coordinate_id": self.coordinate_id,
            "action": self.action.value,
            "revision_id": self.revision_id,
            "source_evidence_refs": list(self.source_evidence_refs),
        }


# Candidate/reference-model spelling.
UnitDesignationEvent = UnitRevisionDesignationEvent


@dataclass(frozen=True, slots=True, match_args=False)
class AvailabilityEvent:
    account_seq: int
    recorded_at: str
    observer_id: str
    manifestation_id: str
    availability: Availability | str
    source_evidence_refs: tuple[str, ...] = ()
    schema: str = "lawvm.source_availability_event.internal.v1"

    kind: Final[SourceEventKind] = SourceEventKind.AVAILABILITY

    def __post_init__(self) -> None:
        _event_seq(self.account_seq)
        _text(self.recorded_at, "recorded_at")
        _token(self.observer_id, "observer_id")
        _hash(self.manifestation_id, "manifestation_id")
        value = self.availability.value if isinstance(self.availability, Availability) else self.availability
        _token(value, "availability")
        object.__setattr__(self, "availability", value)
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    @property
    def event_id(self) -> str:
        return leaf_hash("source_availability_event", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "kind": self.kind.value,
            "account_seq": self.account_seq,
            "recorded_at": self.recorded_at,
            "observer_id": self.observer_id,
            "manifestation_id": self.manifestation_id,
            "availability": self.availability,
            "source_evidence_refs": list(self.source_evidence_refs),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceCorrectionEvent:
    """An account event retaining an existing substrate correction id."""

    account_seq: int
    recorded_at: str
    correction_event_id: str
    source_record_id: str
    from_manifestation_id: str
    to_manifestation_id: str
    delta_account_id: str
    source_evidence_refs: tuple[str, ...] = ()
    legal_effect: str = "none"
    correction_kind: str = "source_correction"
    instrument_ref: str = ""
    effect_from: str = ""
    reviewed: bool = False
    schema: str = "lawvm.source_correction_account_event.internal.v1"

    kind: Final[SourceEventKind] = SourceEventKind.CORRECTION

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _event_seq(self.account_seq)
        _text(self.recorded_at, "recorded_at")
        for name, value in (
            ("correction_event_id", self.correction_event_id),
            ("source_record_id", self.source_record_id),
            ("from_manifestation_id", self.from_manifestation_id),
            ("to_manifestation_id", self.to_manifestation_id),
            ("delta_account_id", self.delta_account_id),
        ):
            _hash(value, name)
        _token(self.legal_effect, "legal_effect")
        _token(self.correction_kind, "correction_kind")
        if type(self.instrument_ref) is not str or self.instrument_ref != self.instrument_ref.strip():
            raise ValueError("instrument_ref must be stripped text")
        if type(self.effect_from) is not str or self.effect_from != self.effect_from.strip():
            raise ValueError("effect_from must be stripped text")
        if type(self.reviewed) is not bool:
            raise TypeError("reviewed must be bool")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    @classmethod
    def from_existing(
        cls,
        correction: OfficialCorrigendumEvent | KeeperCorrectionEvent | ExtractionCorrectionAssertion,
        *,
        account_seq: int,
        recorded_at: str,
        source_record_id: str,
        from_manifestation_id: str,
        to_manifestation_id: str,
        delta_account_id: str,
        source_evidence_refs: tuple[str, ...] = (),
        effect_from: str = "",
    ) -> SourceCorrectionEvent:
        if isinstance(correction, OfficialCorrigendumEvent):
            correction_kind = "official_corrigendum"
            instrument_ref = correction.instrument_ref
            reviewed = False
        elif isinstance(correction, KeeperCorrectionEvent):
            correction_kind = "keeper_republication"
            instrument_ref = ""
            reviewed = False
        elif isinstance(correction, ExtractionCorrectionAssertion):
            correction_kind = "extraction_revision"
            instrument_ref = ""
            reviewed = correction.asserted_under_review
        else:
            raise TypeError("correction must be a substrate source correction event")
        effect = correction.legal_effect
        legal_effect = effect.value if isinstance(effect, LegalEffect) else str(effect)
        return cls(
            account_seq=account_seq,
            recorded_at=recorded_at,
            correction_event_id=correction.correction_event_id,
            source_record_id=source_record_id,
            from_manifestation_id=from_manifestation_id,
            to_manifestation_id=to_manifestation_id,
            delta_account_id=delta_account_id,
            source_evidence_refs=source_evidence_refs or (correction.correction_event_id,),
            legal_effect=legal_effect,
            correction_kind=correction_kind,
            instrument_ref=instrument_ref,
            effect_from=effect_from,
            reviewed=reviewed,
        )

    @property
    def event_id(self) -> str:
        return leaf_hash("source_correction_account_event", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "kind": self.kind.value,
            "account_seq": self.account_seq,
            "recorded_at": self.recorded_at,
            "correction_event_id": self.correction_event_id,
            "source_record_id": self.source_record_id,
            "from_manifestation_id": self.from_manifestation_id,
            "to_manifestation_id": self.to_manifestation_id,
            "delta_account_id": self.delta_account_id,
            "legal_effect": self.legal_effect,
            "correction_kind": self.correction_kind,
            "instrument_ref": self.instrument_ref,
            "effect_from": self.effect_from,
            "reviewed": self.reviewed,
            "source_evidence_refs": list(self.source_evidence_refs),
        }


SourceEvent: TypeAlias = (
    ManifestationObservationEvent
    | ManifestationDesignationEvent
    | UnitRevisionDesignationEvent
    | AvailabilityEvent
    | SourceCorrectionEvent
)


# ---------------------------------------------------------------------------
# Minimal envelope/account seam
# ---------------------------------------------------------------------------

_EVENT_ENVELOPE_DOMAIN = "source_history_event_envelope"
_EVENT_PAYLOAD_DOMAIN = "source_history_event_payload"
_EVENT_ACCOUNT_DOMAIN = "source_history_event_account"


@dataclass(frozen=True, slots=True, match_args=False)
class EventEnvelope:
    """One immutable, evidence-plane source-history event.

    ``event_id`` is supplied by the producer and is checked against
    :attr:`derived_event_id` by :class:`SourceHistoryAccount`; this keeps
    tamper checking independent from the account's declared head.  A producer
    may carry a typed JSON ``payload`` or just its commitment ``payload_root``.
    The latter is useful when raw source bytes are intentionally outside this
    module.  Neither field grants replay or mutation authority.
    """

    event_id: str
    sequence: int
    kind: str
    subject_id: str
    payload_root: str | None = None
    predecessor: str | None = None
    payload: JsonValue | None = None
    authorizes_mutation: bool = False
    replay_authorized: bool = False
    schema: str = "lawvm.source_history_event_envelope.internal.v1"

    def __post_init__(self) -> None:
        _token(self.event_id, "event_id")
        if type(self.sequence) is not int or self.sequence <= 0:
            raise ValueError("sequence must be a positive integer")
        _token(self.kind.value if isinstance(self.kind, Enum) else self.kind, "kind")
        if isinstance(self.kind, Enum):
            object.__setattr__(self, "kind", str(self.kind.value))
        _token(self.subject_id, "subject_id")
        if self.payload_root is not None:
            _token(self.payload_root, "payload_root")
        if self.predecessor is not None:
            _token(self.predecessor, "predecessor")
        if type(self.authorizes_mutation) is not bool or self.authorizes_mutation:
            raise ValueError("source-history events never authorize mutation")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("source-history events are never replay-authorized")
        # Validate the payload's canonical shape at construction, while still
        # retaining the original typed payload as evidence.
        if self.payload is not None:
            leaf_hash(_EVENT_PAYLOAD_DOMAIN, self.payload)

    @property
    def effective_payload_root(self) -> str:
        if self.payload is not None:
            return leaf_hash(_EVENT_PAYLOAD_DOMAIN, self.payload)
        if self.payload_root is not None:
            return self.payload_root
        return leaf_hash(_EVENT_PAYLOAD_DOMAIN, None)

    @property
    def root(self) -> str:
        """Compatibility spelling for the committed payload root."""
        return self.effective_payload_root

    def identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "sequence": self.sequence,
            "kind": self.kind,
            "subject_id": self.subject_id,
            "payload_root": self.effective_payload_root,
            "predecessor": self.predecessor,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    @property
    def derived_event_id(self) -> str:
        return leaf_hash(_EVENT_ENVELOPE_DOMAIN, self.identity_body())

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body = self.identity_body()
        if self.payload is not None:
            body["payload"] = self.payload
        if include_id:
            body["event_id"] = self.event_id
        return body

    @classmethod
    def create(
        cls,
        *,
        sequence: int,
        kind: str,
        subject_id: str,
        payload: JsonValue | None = None,
        payload_root: str | None = None,
        predecessor: str | None = None,
    ) -> EventEnvelope:
        """Create an envelope whose supplied id matches its immutable body."""
        provisional = cls(
            event_id="pending",
            sequence=sequence,
            kind=kind,
            subject_id=subject_id,
            payload_root=payload_root,
            predecessor=predecessor,
            payload=payload,
        )
        return cls(
            event_id=provisional.derived_event_id,
            sequence=sequence,
            kind=kind,
            subject_id=subject_id,
            payload_root=payload_root,
            predecessor=predecessor,
            payload=payload,
        )


def derive_event_envelope_id(event: EventEnvelope) -> str:
    """Recompute one event id without trusting the supplied id."""
    return event.derived_event_id


@dataclass(frozen=True, slots=True, match_args=False)
class SourceHistoryAccount:
    """An append-only ordered event account with an independently checked head."""

    events: tuple[EventEnvelope, ...] = ()
    head_root: str | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", tuple(self.events))
        for event in self.events:
            if not isinstance(event, EventEnvelope):
                raise TypeError("events must contain EventEnvelope values")
        if self.head_root is None:
            try:
                derived = derive_source_history_root(self.events)
            except ValueError:
                # A duplicate event id is itself a retained residual.  Keep a
                # deterministic placeholder so construction remains possible
                # and ``validate`` can report the duplicate instead of raising
                # before the account is inspectable.
                derived = leaf_hash(
                    _EVENT_ACCOUNT_DOMAIN,
                    {"invalid_event_ids": [event.event_id for event in self.events]},
                )
            object.__setattr__(self, "head_root", derived)
        else:
            _token(self.head_root, "head_root")

    @property
    def root(self) -> str:
        """Alias retained for callers that call the account commitment ``root``."""
        if self.head_root is None:
            raise AssertionError("invariant violated: self.head_root is not None")
        return self.head_root

    @property
    def head_sequence(self) -> int:
        return max((event.sequence for event in self.events), default=0)

    def validate(self) -> tuple[SourceHistoryResidual, ...]:
        """Return every structural disagreement; never silently drop an event."""
        residuals: list[SourceHistoryResidual] = []
        events = self.events
        by_sequence: dict[int, EventEnvelope] = {}
        by_id: dict[str, EventEnvelope] = {}
        for event in events:
            if event.sequence in by_sequence:
                residuals.append(_residual(SourceResidualCode.DUPLICATE_SEQUENCE, str(event.sequence), "event sequence is duplicated"))
            else:
                by_sequence[event.sequence] = event
            if event.event_id in by_id:
                residuals.append(_residual(SourceResidualCode.DUPLICATE_EVENT, event.event_id, "event id is duplicated"))
            else:
                by_id[event.event_id] = event
            if event.event_id != event.derived_event_id:
                residuals.append(_residual(SourceResidualCode.EVENT_ID_MISMATCH, event.event_id, "event id does not match its envelope body"))
            if event.payload is not None and event.payload_root is not None and event.payload_root != event.effective_payload_root:
                residuals.append(_residual(SourceResidualCode.PAYLOAD_ROOT_MISMATCH, event.event_id, "payload root does not match payload"))
            if event.authorizes_mutation or event.replay_authorized:
                residuals.append(_residual(SourceResidualCode.AUTHORITY_FLAG, event.event_id, "source-history event carries an authority flag"))

        if events and set(by_sequence) != set(range(1, max(by_sequence) + 1)):
            residuals.append(_residual(SourceResidualCode.NON_DENSE_SEQUENCE, "events", "event sequence must be dense from one"))
        if tuple(event.sequence for event in events) != tuple(sorted(by_sequence)):
            residuals.append(_residual(SourceResidualCode.EVENT_ORDER, "events", "events are not serialized in sequence order"))

        for event in events:
            predecessor = event.predecessor
            if predecessor is None:
                continue
            previous = by_id.get(predecessor)
            if previous is None:
                residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "predecessor is not retained"))
            elif previous.sequence >= event.sequence:
                residuals.append(_residual(SourceResidualCode.PREDECESSOR_FORWARD, event.event_id, "predecessor must precede the event"))

        # A predecessor chain is a small DAG in this account.  The forward-edge
        # check above catches normal cycles; retain an explicit cycle residual
        # for malformed envelopes whose sequence numbers were also tampered.
        for event in events:
            seen: set[str] = set()
            node: EventEnvelope | None = event
            while node is not None and node.predecessor is not None:
                if node.event_id in seen:
                    residuals.append(_residual(SourceResidualCode.PREDECESSOR_CYCLE, event.event_id, "predecessor chain contains a cycle"))
                    break
                seen.add(node.event_id)
                node = by_id.get(node.predecessor)

        grouped: dict[tuple[str, str], list[EventEnvelope]] = {}
        for event in events:
            grouped.setdefault((event.kind, event.subject_id), []).append(event)
        for subject, grouped_events in grouped.items():
            roots = {event.effective_payload_root for event in grouped_events}
            if len(roots) > 1:
                for event in grouped_events:
                    has_successor = any(
                        other.predecessor == event.event_id
                        for other in grouped_events
                        if other is not event
                    )
                    if event.predecessor is None and not has_successor:
                        residuals.append(_residual(SourceResidualCode.CONFLICTING_EVENT, event.event_id, f"conflicting payloads for {subject[0]}:{subject[1]} lack lineage"))

        try:
            expected_head = derive_source_history_root(events)
        except ValueError:
            expected_head = None
        if expected_head is not None and self.head_root != expected_head:
            residuals.append(_residual(SourceResidualCode.HEAD_ROOT_MISMATCH, "head_root", "declared account head does not match retained events"))
        return _dedupe_residuals(residuals)

    @property
    def residuals(self) -> tuple[SourceHistoryResidual, ...]:
        return self.validate()

    @property
    def valid(self) -> bool:
        return not self.validate()


def derive_source_history_root(events: tuple[EventEnvelope, ...] | list[EventEnvelope]) -> str:
    """Derive the ordered event root from event ids, independently of head_root."""
    ordered = sorted(tuple(events), key=lambda event: event.sequence)
    return seq_root(_EVENT_ACCOUNT_DOMAIN, tuple(event.event_id for event in ordered))


def check_source_history_account(account: SourceHistoryAccount) -> tuple[SourceHistoryResidual, ...]:
    """Typed residual-producing account checker."""
    return account.validate()


@dataclass(frozen=True, slots=True, match_args=False)
class UnitCorrespondence:
    relation: UnitDeltaRelation
    old_revision_ids: tuple[str, ...]
    new_revision_ids: tuple[str, ...]
    rationale_code: str
    source_evidence_refs: tuple[str, ...] = ()

    # Friendly aliases used by the algebra/reference model.
    @property
    def kind(self) -> UnitDeltaRelation:
        return self.relation

    @property
    def from_revision_ids(self) -> tuple[str, ...]:
        return self.old_revision_ids

    @property
    def to_revision_ids(self) -> tuple[str, ...]:
        return self.new_revision_ids

    def __post_init__(self) -> None:
        if not isinstance(self.relation, UnitDeltaRelation):
            raise TypeError("relation must be UnitDeltaRelation")
        object.__setattr__(self, "old_revision_ids", _sorted_unique(self.old_revision_ids))
        object.__setattr__(self, "new_revision_ids", _sorted_unique(self.new_revision_ids))
        _token(self.rationale_code, "rationale_code")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))
        left, right = len(self.old_revision_ids), len(self.new_revision_ids)
        expected = {
            UnitDeltaRelation.EQUIVALENT: (1, 1),
            UnitDeltaRelation.REPLACED: (1, 1),
            UnitDeltaRelation.INSERTED: (0, 1),
            UnitDeltaRelation.DELETED: (1, 0),
        }
        if self.relation in expected and (left, right) != expected[self.relation]:
            raise SourceDeltaError(f"{self.relation.value} correspondence has wrong cardinality")
        if self.relation is UnitDeltaRelation.SPLIT and not (left == 1 and right >= 2):
            raise SourceDeltaError("split correspondence must be 1 -> N, N>=2")
        if self.relation is UnitDeltaRelation.MERGED and not (left >= 2 and right == 1):
            raise SourceDeltaError("merged correspondence must be N -> 1, N>=2")
        if self.relation is UnitDeltaRelation.UNCLASSIFIED and left + right == 0:
            raise SourceDeltaError("unclassified correspondence must name a unit")

    @property
    def correspondence_id(self) -> str:
        return leaf_hash("source_unit_correspondence", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "relation": self.relation.value,
            "old_revision_ids": list(self.old_revision_ids),
            "new_revision_ids": list(self.new_revision_ids),
            "rationale_code": self.rationale_code,
            "source_evidence_refs": list(self.source_evidence_refs),
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceUnitDeltaAccount:
    source_record_id: str
    from_manifestation_id: str
    to_manifestation_id: str
    old_revision_ids: tuple[str, ...]
    new_revision_ids: tuple[str, ...]
    correspondences: tuple[UnitCorrespondence, ...]
    classifier_profile_id: str = "lawvm.source_unit_delta.internal.v1"

    @property
    def from_revision_ids(self) -> tuple[str, ...]:
        return self.old_revision_ids

    @property
    def to_revision_ids(self) -> tuple[str, ...]:
        return self.new_revision_ids

    def __post_init__(self) -> None:
        _hash(self.source_record_id, "source_record_id")
        _hash(self.from_manifestation_id, "from_manifestation_id")
        _hash(self.to_manifestation_id, "to_manifestation_id")
        object.__setattr__(self, "old_revision_ids", _sorted_unique(self.old_revision_ids))
        object.__setattr__(self, "new_revision_ids", _sorted_unique(self.new_revision_ids))
        _token(self.classifier_profile_id, "classifier_profile_id")
        old_seen: list[str] = []
        new_seen: list[str] = []
        for correspondence in self.correspondences:
            old_seen.extend(correspondence.old_revision_ids)
            new_seen.extend(correspondence.new_revision_ids)
        if len(old_seen) != len(set(old_seen)):
            raise SourceDeltaError("old revision appears in multiple correspondences")
        if len(new_seen) != len(set(new_seen)):
            raise SourceDeltaError("new revision appears in multiple correspondences")
        if set(old_seen) != set(self.old_revision_ids):
            raise SourceDeltaError("old revision population is not exactly covered")
        if set(new_seen) != set(self.new_revision_ids):
            raise SourceDeltaError("new revision population is not exactly covered")

    @property
    def correspondence_root(self) -> str:
        return set_root(
            "source_unit_correspondence",
            tuple(item.correspondence_id for item in self.correspondences),
        )

    @property
    def delta_account_id(self) -> str:
        return leaf_hash("source_unit_delta_account", self.to_canonical_dict(include_id=False))

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.source_unit_delta_account.internal.v1",
            "source_record_id": self.source_record_id,
            "from_manifestation_id": self.from_manifestation_id,
            "to_manifestation_id": self.to_manifestation_id,
            "old_revision_root": set_root("source_unit_revision", self.old_revision_ids),
            "new_revision_root": set_root("source_unit_revision", self.new_revision_ids),
            "correspondence_root": self.correspondence_root,
            "classifier_profile_id": self.classifier_profile_id,
            "old_revision_ids": list(self.old_revision_ids),
            "new_revision_ids": list(self.new_revision_ids),
            "correspondences": [
                item.to_canonical_dict()
                for item in sorted(self.correspondences, key=lambda value: value.correspondence_id)
            ],
        }
        if include_id:
            body["delta_account_id"] = self.delta_account_id
        return body

    @property
    def residuals(self) -> tuple[SourceHistoryResidual, ...]:
        """Validate the relation account without granting it authority."""
        return check_unit_delta_account(self)

    @property
    def valid(self) -> bool:
        return not self.residuals


@dataclass(frozen=True, slots=True, match_args=False)
class DeltaAssessment:
    delta_account_id: str
    relation_status: str
    changed_semantic: bool
    residuals: tuple[SourceHistoryResidual, ...] = ()
    status: SourceDeltaStatus = SourceDeltaStatus.EXACT
    changed_dimensions: tuple[SourceDependencyDimension, ...] = ()
    affected_coordinate_ids: tuple[str, ...] = ()
    recompute_class: SourceRecomputeClass = SourceRecomputeClass.NONE

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "delta_account_id": self.delta_account_id,
            "relation_status": self.relation_status,
            "changed_semantic": self.changed_semantic,
            "status": self.status.value,
            "changed_dimensions": [item.value for item in self.changed_dimensions],
            "affected_coordinate_ids": list(self.affected_coordinate_ids),
            "recompute_class": self.recompute_class.value,
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }

    @property
    def assessment_id(self) -> str:
        return leaf_hash("source_delta_assessment", self.to_canonical_dict())


@dataclass(frozen=True, slots=True, match_args=False)
class SourceCorrectionRecord:
    """Account metadata for an existing correction id; evidence is retained."""

    correction_event_id: str
    account_seq: int
    source_record_id: str
    from_manifestation_id: str
    to_manifestation_id: str
    delta_account_id: str
    source_evidence_refs: tuple[str, ...] = ()
    legal_effect: str = "none"
    correction_kind: str = "source_correction"
    instrument_ref: str = ""
    effect_from: str = ""
    reviewed: bool = False

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _event_seq(self.account_seq)
        for name, value in (
            ("correction_event_id", self.correction_event_id),
            ("source_record_id", self.source_record_id),
            ("from_manifestation_id", self.from_manifestation_id),
            ("to_manifestation_id", self.to_manifestation_id),
            ("delta_account_id", self.delta_account_id),
        ):
            _hash(value, name)
        _token(self.correction_kind, "correction_kind")
        _token(self.legal_effect, "legal_effect")
        if type(self.instrument_ref) is not str or self.instrument_ref != self.instrument_ref.strip():
            raise ValueError("instrument_ref must be stripped text")
        if type(self.effect_from) is not str or self.effect_from != self.effect_from.strip():
            raise ValueError("effect_from must be stripped text")
        if type(self.reviewed) is not bool:
            raise TypeError("reviewed must be bool")
        object.__setattr__(self, "source_evidence_refs", _sorted_unique(self.source_evidence_refs))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "correction_event_id": self.correction_event_id,
            "account_seq": self.account_seq,
            "source_record_id": self.source_record_id,
            "from_manifestation_id": self.from_manifestation_id,
            "to_manifestation_id": self.to_manifestation_id,
            "delta_account_id": self.delta_account_id,
            "correction_kind": self.correction_kind,
            "legal_effect": self.legal_effect,
            "instrument_ref": self.instrument_ref,
            "effect_from": self.effect_from,
            "reviewed": self.reviewed,
            "source_evidence_refs": list(self.source_evidence_refs),
        }

    @classmethod
    def from_existing(
        cls,
        correction: OfficialCorrigendumEvent | KeeperCorrectionEvent | ExtractionCorrectionAssertion,
        *,
        account_seq: int,
        source_record_id: str,
        from_manifestation_id: str,
        to_manifestation_id: str,
        delta_account_id: str,
        source_evidence_refs: tuple[str, ...] = (),
        effect_from: str = "",
    ) -> SourceCorrectionRecord:
        """Project one concrete substrate correction into the source account.

        This is a source-only crosswalk.  It preserves the correction object's
        stable id and witness; it never turns the correction into an operation.
        ``legal_effect`` is copied for official corrigenda and retained as
        evidence for keeper/extraction events so an invalid assertion can be
        reported instead of silently normalized away.
        """
        if isinstance(correction, OfficialCorrigendumEvent):
            correction_kind = "official_corrigendum"
            instrument_ref = correction.instrument_ref
            reviewed = False
        elif isinstance(correction, KeeperCorrectionEvent):
            correction_kind = "keeper_republication"
            instrument_ref = ""
            reviewed = False
        elif isinstance(correction, ExtractionCorrectionAssertion):
            correction_kind = "extraction_revision"
            instrument_ref = ""
            reviewed = correction.asserted_under_review
        else:
            raise TypeError("correction must be a substrate source correction event")
        effect = correction.legal_effect
        legal_effect = effect.value if isinstance(effect, LegalEffect) else str(effect)
        return cls(
            correction_event_id=correction.correction_event_id,
            account_seq=account_seq,
            source_record_id=source_record_id,
            from_manifestation_id=from_manifestation_id,
            to_manifestation_id=to_manifestation_id,
            delta_account_id=delta_account_id,
            source_evidence_refs=source_evidence_refs or (correction.correction_event_id,),
            legal_effect=legal_effect,
            correction_kind=correction_kind,
            instrument_ref=instrument_ref,
            effect_from=effect_from,
            reviewed=reviewed,
        )


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccountHead:
    """Derived immutable head and named roots for one source-account prefix."""

    source_ledger_head: int
    event_root: str
    source_record_root: str
    coordinate_root: str
    manifestation_root: str
    revision_root: str
    delta_root: str
    correction_root: str
    source_account_root: str

    @property
    def account_head(self) -> int:
        return self.source_ledger_head

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "source_ledger_head": self.source_ledger_head,
            "event_root": self.event_root,
            "source_record_root": self.source_record_root,
            "coordinate_root": self.coordinate_root,
            "manifestation_root": self.manifestation_root,
            "revision_root": self.revision_root,
            "delta_root": self.delta_root,
            "correction_root": self.correction_root,
            "source_account_root": self.source_account_root,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceAccount:
    """Append-only source objects and events; validity is independently checked."""

    records: tuple[SourceRecord, ...] = ()
    manifestations: tuple[SourceManifestation, ...] = ()
    coordinates: tuple[SourceUnitCoordinate, ...] = ()
    revisions: tuple[SourceUnitRevision, ...] = ()
    delta_accounts: tuple[SourceUnitDeltaAccount, ...] = ()
    corrections: tuple[SourceCorrectionRecord, ...] = ()
    events: tuple[SourceEvent, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def record_map(self) -> dict[str, SourceRecord]:
        return {item.source_record_id: item for item in self.records}

    @property
    def manifestation_map(self) -> dict[str, SourceManifestation]:
        return {item.manifestation_id: item for item in self.manifestations}

    @property
    def coordinate_map(self) -> dict[str, SourceUnitCoordinate]:
        return {item.coordinate_id: item for item in self.coordinates}

    @property
    def revision_map(self) -> dict[str, SourceUnitRevision]:
        return {item.revision_id: item for item in self.revisions}

    @property
    def delta_map(self) -> dict[str, SourceUnitDeltaAccount]:
        return {item.delta_account_id: item for item in self.delta_accounts}

    @property
    def correction_map(self) -> dict[str, SourceCorrectionRecord]:
        return {item.correction_event_id: item for item in self.corrections}

    @property
    def source_record_ids(self) -> tuple[str, ...]:
        event_ids = {
            source_record_id
            for event in self.events
            if (source_record_id := _event_source_record_id(event)) is not None
        }
        return tuple(
            sorted(
                {
                    item.source_record_id for item in self.records
                }
                | {item.source_record_id for item in self.manifestations}
                | {item.source_record_id for item in self.coordinates}
                | {item.source_record_id for item in self.corrections}
                | event_ids
            )
        )

    @property
    def coordinate_ids(self) -> tuple[str, ...]:
        event_ids = {
            coordinate_id
            for event in self.events
            if (coordinate_id := _event_coordinate_id(event)) is not None
        }
        return tuple(
            sorted(
                {item.coordinate_id for item in self.coordinates}
                | {item.coordinate_id for item in self.revisions}
                | event_ids
            )
        )

    @property
    def account_head(self) -> SourceAccountHead:
        return derive_source_account_head(self)

    @property
    def head(self) -> SourceAccountHead:
        return self.account_head

    def validate(self, *, up_to: int | None = None) -> tuple[SourceHistoryResidual, ...]:
        """Return all structural residuals; no invalid lane is silently dropped."""
        history = _bounded_source_account(self, up_to) if up_to is not None else self
        residuals: list[SourceHistoryResidual] = []
        events = tuple(sorted(history.events, key=lambda item: item.account_seq))
        if len({item.account_seq for item in events}) != len(events):
            residuals.append(_residual(SourceResidualCode.DUPLICATE_SEQUENCE, "events", "account_seq is not unique"))
        if events:
            expected = set(range(1, max(item.account_seq for item in events) + 1))
            actual = {item.account_seq for item in events}
            if actual != expected:
                residuals.append(_residual(SourceResidualCode.NON_DENSE_SEQUENCE, "events", f"expected 1..{max(actual)}, got {sorted(actual)}"))
        for label, values in (("records", history.records), ("manifestations", history.manifestations), ("coordinates", history.coordinates), ("revisions", history.revisions), ("delta_accounts", history.delta_accounts), ("corrections", history.corrections)):
            ids = [_object_id(value) for value in values]
            if len(ids) != len(set(ids)):
                residuals.append(_residual(SourceResidualCode.DUPLICATE_EVENT, label, "duplicate object identity"))
        records = history.record_map
        manifestations = history.manifestation_map
        coordinates = history.coordinate_map
        revisions = history.revision_map
        deltas = history.delta_map
        for item in history.manifestations:
            if item.source_record_id not in records:
                residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, item.manifestation_id, "manifestation source_record_id is not retained"))
            superseded_id = item.supersedes_manifestation_id
            if superseded_id is None:
                continue
            superseded = manifestations.get(superseded_id)
            if superseded is None:
                residuals.append(_residual(SourceResidualCode.SUPERSESSION_REFERENCE_MISSING, item.manifestation_id, "manifestation supersedes an unretained manifestation", refs=(superseded_id,)))
            elif superseded_id == item.manifestation_id:
                residuals.append(_residual(SourceResidualCode.SUPERSESSION_SELF_REFERENCE, item.manifestation_id, "manifestation cannot supersede itself"))
            elif superseded.source_record_id != item.source_record_id:
                residuals.append(_residual(SourceResidualCode.SUPERSESSION_RECORD_MISMATCH, item.manifestation_id, "manifestation supersession crosses source records", refs=(item.source_record_id, superseded.source_record_id)))
        for item in history.coordinates:
            if item.source_record_id not in records:
                residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, item.coordinate_id, "coordinate source_record_id is not retained"))
        for item in history.revisions:
            coordinate = coordinates.get(item.coordinate_id)
            manifestation = manifestations.get(item.manifestation_id)
            if coordinate is None or manifestation is None:
                residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, item.revision_id, "revision references unknown coordinate or manifestation"))
            elif coordinate.source_record_id != manifestation.source_record_id:
                residuals.append(_residual(SourceResidualCode.WRONG_RECORD_REFERENCE, item.revision_id, "revision joins different source records"))
        for item in history.delta_accounts:
            left = manifestations.get(item.from_manifestation_id)
            right = manifestations.get(item.to_manifestation_id)
            if left is None or right is None or left.source_record_id != item.source_record_id or right.source_record_id != item.source_record_id:
                residuals.append(_residual(SourceResidualCode.DELTA_ENDPOINT_MISMATCH, item.delta_account_id, "delta endpoint/reference closure failed"))
            residuals.extend(_delta_residuals(item, revisions))
        for item in history.corrections:
            record = records.get(item.source_record_id)
            left = manifestations.get(item.from_manifestation_id)
            right = manifestations.get(item.to_manifestation_id)
            if record is None:
                residuals.append(_residual(SourceResidualCode.CORRECTION_RECORD_MISSING, item.correction_event_id, "correction source_record_id is not retained", refs=(item.source_record_id,)))
            if left is None or right is None:
                residuals.append(_residual(SourceResidualCode.CORRECTION_ENDPOINT_INVALID, item.correction_event_id, "correction manifestation endpoint is not retained", refs=(item.from_manifestation_id, item.to_manifestation_id)))
            elif left.source_record_id != item.source_record_id or right.source_record_id != item.source_record_id:
                residuals.append(_residual(SourceResidualCode.CORRECTION_ENDPOINT_INVALID, item.correction_event_id, "correction endpoints cross source records", refs=(item.source_record_id, left.source_record_id, right.source_record_id)))
            delta = deltas.get(item.delta_account_id)
            if delta is None or delta.source_record_id != item.source_record_id or delta.from_manifestation_id != item.from_manifestation_id or delta.to_manifestation_id != item.to_manifestation_id:
                residuals.append(_residual(SourceResidualCode.DELTA_ENDPOINT_MISMATCH, item.correction_event_id, "correction does not close over its delta account"))
            residuals.extend(_correction_record_residuals(item))
            matching_events = [event for event in events if isinstance(event, SourceCorrectionEvent) and event.correction_event_id == item.correction_event_id]
            if not matching_events:
                residuals.append(_residual(SourceResidualCode.CORRECTION_RECORD_MISSING, item.correction_event_id, "correction record has no linked correction event"))
            elif len(matching_events) > 1:
                residuals.append(_residual(SourceResidualCode.DUPLICATE_CORRECTION, item.correction_event_id, "correction record has multiple linked correction events"))
            else:
                residuals.extend(_correction_event_link_residuals(matching_events[0], item))
        for event in events:
            residuals.extend(_event_reference_residuals(history, event))
        residuals.extend(_correction_cycles(history.corrections))
        return _dedupe_residuals(residuals)


def _event_source_record_id(event: SourceEvent) -> str | None:
    """Return the source-record identity carried by a typed event, if any."""

    if isinstance(
        event,
        (ManifestationObservationEvent, ManifestationDesignationEvent, SourceCorrectionEvent),
    ):
        return event.source_record_id
    return None


def _event_coordinate_id(event: SourceEvent) -> str | None:
    """Return the coordinate identity carried by a typed event, if any."""

    if isinstance(event, UnitRevisionDesignationEvent):
        return event.coordinate_id
    return None


_SourceAccountObject: TypeAlias = (
    SourceRecord
    | SourceManifestation
    | SourceUnitCoordinate
    | SourceUnitRevision
    | SourceUnitDeltaAccount
    | SourceCorrectionRecord
)


def _object_id(value: _SourceAccountObject) -> str:
    """Return an identity using the closed source-account object vocabulary."""

    if isinstance(value, SourceRecord):
        return value.source_record_id
    if isinstance(value, SourceManifestation):
        return value.manifestation_id
    if isinstance(value, SourceUnitCoordinate):
        return value.coordinate_id
    if isinstance(value, SourceUnitRevision):
        return value.revision_id
    if isinstance(value, SourceUnitDeltaAccount):
        return value.delta_account_id
    if isinstance(value, SourceCorrectionRecord):
        return value.correction_event_id
    raise TypeError(f"unsupported source-account object: {type(value).__name__}")


def _residual(code: SourceResidualCode, subject: str, detail: str, *, refs: tuple[str, ...] = ()) -> SourceHistoryResidual:
    return SourceHistoryResidual(code, subject, detail, True, refs)


def _dedupe_residuals(values: list[SourceHistoryResidual]) -> tuple[SourceHistoryResidual, ...]:
    return tuple(sorted({item.residual_id: item for item in values}.values(), key=lambda item: item.residual_id))


def _delta_residuals(delta: SourceUnitDeltaAccount, revisions: dict[str, SourceUnitRevision]) -> list[SourceHistoryResidual]:
    residuals: list[SourceHistoryResidual] = []
    for item in (*delta.old_revision_ids, *delta.new_revision_ids):
        if item not in revisions:
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, item, "delta references unknown revision"))
    for correspondence in delta.correspondences:
        if correspondence.relation is UnitDeltaRelation.UNCLASSIFIED:
            residuals.append(_residual(SourceResidualCode.UNCLASSIFIED_DELTA, correspondence.correspondence_id, "unclassified correspondence is blocking"))
        if correspondence.relation is UnitDeltaRelation.EQUIVALENT and correspondence.old_revision_ids and correspondence.new_revision_ids:
            old = revisions.get(correspondence.old_revision_ids[0])
            new = revisions.get(correspondence.new_revision_ids[0])
            if old is not None and new is not None:
                if (old.semantic_text_hash, old.structure_root, old.semantic_metadata_root) != (new.semantic_text_hash, new.structure_root, new.semantic_metadata_root):
                    residuals.append(_residual(SourceResidualCode.UNCLASSIFIED_DELTA, correspondence.correspondence_id, "equivalent hides a semantic commitment change"))
    return residuals


def _correction_record_residuals(correction: SourceCorrectionRecord) -> list[SourceHistoryResidual]:
    """Validate correction-kind ownership without discarding the record."""
    residuals: list[SourceHistoryResidual] = []
    kind = correction.correction_kind
    official = {"official_corrigendum", "official", "corrigendum"}
    keeper = {"keeper_republication", "keeper_correction"}
    extraction = {"extraction_revision", "extraction_correction"}
    if kind not in official | keeper | extraction | {"source_correction"}:
        residuals.append(_residual(SourceResidualCode.CORRECTION_KIND_INVALID, correction.correction_event_id, f"unknown correction kind {kind!r}"))
        return residuals
    if kind in official:
        if not correction.instrument_ref:
            residuals.append(_residual(SourceResidualCode.CORRECTION_INSTRUMENT_MISSING, correction.correction_event_id, "official corrigendum has no instrument witness"))
        if correction.legal_effect == LegalEffect.NONE.value:
            residuals.append(_residual(SourceResidualCode.CORRECTION_KIND_INVALID, correction.correction_event_id, "official corrigendum legal effect is unclassified"))
        if correction.legal_effect in {LegalEffect.RELATES_BACK.value, LegalEffect.FROM_CORRECTION_DATE.value} and not correction.effect_from:
            residuals.append(_residual(SourceResidualCode.CORRECTION_KIND_INVALID, correction.correction_event_id, "temporal official corrigendum has no effect_from witness"))
    elif kind in keeper:
        if correction.from_manifestation_id == correction.to_manifestation_id:
            residuals.append(_residual(SourceResidualCode.CORRECTION_ENDPOINT_INVALID, correction.correction_event_id, "keeper republication must name two manifestations"))
        if correction.legal_effect in {LegalEffect.RELATES_BACK.value, LegalEffect.FROM_CORRECTION_DATE.value, LegalEffect.UNRESOLVED.value} or correction.effect_from or correction.instrument_ref:
            residuals.append(_residual(SourceResidualCode.CORRECTION_LEGAL_EFFECT_FORBIDDEN, correction.correction_event_id, "keeper republication cannot author legal effect"))
    elif kind in extraction:
        if correction.from_manifestation_id != correction.to_manifestation_id:
            residuals.append(_residual(SourceResidualCode.CORRECTION_ENDPOINT_INVALID, correction.correction_event_id, "extraction revision must keep raw manifestation fixed"))
        if correction.legal_effect in {LegalEffect.RELATES_BACK.value, LegalEffect.FROM_CORRECTION_DATE.value, LegalEffect.UNRESOLVED.value} or correction.effect_from or correction.instrument_ref:
            residuals.append(_residual(SourceResidualCode.CORRECTION_LEGAL_EFFECT_FORBIDDEN, correction.correction_event_id, "extraction revision cannot author legal effect"))
        if not correction.reviewed:
            residuals.append(_residual(SourceResidualCode.CORRECTION_REVIEW_MISSING, correction.correction_event_id, "extraction revision lacks reviewed witness"))
    return residuals


def _correction_event_link_residuals(
    event: SourceCorrectionEvent,
    correction: SourceCorrectionRecord,
) -> list[SourceHistoryResidual]:
    """Check that a correction event is an exact projection of its record.

    The account event is deliberately a separately hashed observation.  Its
    link to the retained correction record therefore has to be checked field by
    field; matching only ``correction_event_id`` would allow a producer to
    retain a semantically different event beside the same correction row.
    """

    residuals: list[SourceHistoryResidual] = []
    if event.source_record_id != correction.source_record_id:
        residuals.append(
            _residual(
                SourceResidualCode.CORRECTION_EVENT_RECORD_MISMATCH,
                event.event_id,
                "correction event source_record_id differs from linked correction record",
                refs=(event.source_record_id, correction.source_record_id),
            )
        )
    if (
        event.from_manifestation_id != correction.from_manifestation_id
        or event.to_manifestation_id != correction.to_manifestation_id
        or event.delta_account_id != correction.delta_account_id
    ):
        residuals.append(
            _residual(
                SourceResidualCode.CORRECTION_EVENT_ENDPOINT_MISMATCH,
                event.event_id,
                "correction event endpoints or delta differ from linked correction record",
                refs=(
                    event.from_manifestation_id,
                    event.to_manifestation_id,
                    event.delta_account_id,
                    correction.from_manifestation_id,
                    correction.to_manifestation_id,
                    correction.delta_account_id,
                ),
            )
        )
    if event.account_seq != correction.account_seq:
        residuals.append(
            _residual(
                SourceResidualCode.CORRECTION_EVENT_SEQUENCE_MISMATCH,
                event.event_id,
                "correction event account_seq differs from linked correction record",
                refs=(str(event.account_seq), str(correction.account_seq)),
            )
        )
    if (
        event.legal_effect != correction.legal_effect
        or event.correction_kind != correction.correction_kind
        or event.instrument_ref != correction.instrument_ref
        or event.effect_from != correction.effect_from
        or event.reviewed != correction.reviewed
    ):
        residuals.append(
            _residual(
                SourceResidualCode.CORRECTION_EVENT_SEMANTIC_MISMATCH,
                event.event_id,
                "correction event semantic fields differ from linked correction record",
            )
        )
    return residuals


# Short names used by the source-history algebra.  The longer names above are
# retained because they make the source-unit/revision distinction explicit.
UnitDelta = UnitCorrespondence
UnitDeltaAccount = SourceUnitDeltaAccount


def check_unit_delta_account(
    account: SourceUnitDeltaAccount,
    revisions: dict[str, SourceUnitRevision] | None = None,
) -> tuple[SourceHistoryResidual, ...]:
    """Return the total old/new relation residuals for one delta account.

    Construction already rejects duplicate ownership and population shortfall;
    this checker owns the remaining typed semantic checks, notably the blocking
    ``unclassified`` relation.  A caller that has not retained revision rows
    can still check relation cardinality and unclassified blocking by omitting
    ``revisions``.
    """
    if not isinstance(account, SourceUnitDeltaAccount):
        raise TypeError("account must be SourceUnitDeltaAccount")
    if revisions is None:
        return _dedupe_residuals(
            [
                _residual(
                    SourceResidualCode.UNCLASSIFIED_DELTA,
                    item.correspondence_id,
                    "unclassified correspondence is blocking",
                )
                for item in account.correspondences
                if item.relation is UnitDeltaRelation.UNCLASSIFIED
            ]
        )
    return _dedupe_residuals(_delta_residuals(account, revisions))


def _event_reference_residuals(account: SourceAccount, event: SourceEvent) -> list[SourceHistoryResidual]:
    residuals: list[SourceHistoryResidual] = []
    if isinstance(event, (ManifestationObservationEvent, ManifestationDesignationEvent)):
        manifestation_id = event.manifestation_id
        if manifestation_id is not None and manifestation_id not in account.manifestation_map:
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "event references unknown manifestation"))
        if event.source_record_id not in account.record_map:
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "event references unknown source record"))
        elif manifestation_id is not None and account.manifestation_map.get(manifestation_id) is not None and account.manifestation_map[manifestation_id].source_record_id != event.source_record_id:
            residuals.append(_residual(SourceResidualCode.WRONG_RECORD_REFERENCE, event.event_id, "event manifestation belongs to another record"))
    elif isinstance(event, AvailabilityEvent):
        if event.manifestation_id not in account.manifestation_map:
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "availability references unknown manifestation"))
    elif isinstance(event, UnitRevisionDesignationEvent):
        revision = account.revision_map.get(event.revision_id or "")
        if event.coordinate_id not in account.coordinate_map or (event.revision_id is not None and (revision is None or revision.coordinate_id != event.coordinate_id)):
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "unit designation references unknown coordinate/revision"))
    elif isinstance(event, SourceCorrectionEvent):
        correction = account.correction_map.get(event.correction_event_id)
        delta = account.delta_map.get(event.delta_account_id)
        if correction is None:
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "correction event id is not retained"))
        if delta is None:
            residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, event.event_id, "correction delta account is not retained"))
        if correction is not None:
            residuals.extend(_correction_event_link_residuals(event, correction))
    return residuals


def _correction_cycles(corrections: tuple[SourceCorrectionRecord, ...]) -> list[SourceHistoryResidual]:
    grouped: dict[str, set[str]] = {}
    for item in corrections:
        if item.from_manifestation_id != item.to_manifestation_id:
            grouped.setdefault(item.from_manifestation_id, set()).add(item.to_manifestation_id)
    residuals: list[SourceHistoryResidual] = []
    for start, destinations in grouped.items():
        if len(destinations) > 1:
            residuals.append(_residual(SourceResidualCode.CORRECTION_LINEAGE_BRANCH, start, "manifestation correction lineage has multiple destinations"))
    edges = {start: next(iter(destinations)) for start, destinations in grouped.items() if len(destinations) == 1}
    for start in edges:
        seen: set[str] = set()
        node = start
        while node in edges:
            if node in seen:
                residuals.append(_residual(SourceResidualCode.CORRECTION_CYCLE, start, "manifestation correction lineage contains a cycle"))
                break
            seen.add(node)
            node = edges[node]
    return residuals


def _bounded_source_account(
    account: SourceAccount,
    up_to: int | None,
) -> SourceAccount:
    """Return the immutable source population visible at an account head.

    Source rows do not carry an introduction sequence of their own.  The typed
    event/correction rows are therefore the only available witnesses for a
    historical prefix.  This helper mirrors ``derive_source_account_head`` and
    is intentionally shared by validation, selection, and bundle checking so a
    prefix cannot commit one population while resolving another.  At the live
    head the account's complete retained population is current by definition;
    this also keeps unreferenced-but-committed source records/coordinates in the
    live source-account root.
    """

    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if up_to is None:
        return account
    if type(up_to) is not int or up_to < 0:
        raise ValueError("up_to must be a non-negative integer or None")
    live_head = max((item.account_seq for item in account.events), default=0)
    if up_to >= live_head:
        return account

    events = tuple(
        sorted(
            (item for item in account.events if item.account_seq <= up_to),
            key=lambda item: item.account_seq,
        )
    )
    record_ids: set[str] = set()
    manifestation_ids: set[str] = set()
    coordinate_ids: set[str] = set()
    revision_ids: set[str] = set()
    delta_ids: set[str] = set()
    correction_ids: set[str] = set()
    for event in events:
        if isinstance(event, (ManifestationObservationEvent, AvailabilityEvent)):
            manifestation_ids.add(event.manifestation_id)
            manifestation = account.manifestation_map.get(event.manifestation_id)
            if manifestation is not None:
                record_ids.add(manifestation.source_record_id)
        elif isinstance(event, ManifestationDesignationEvent):
            if event.manifestation_id is not None:
                manifestation_ids.add(event.manifestation_id)
                manifestation = account.manifestation_map.get(event.manifestation_id)
                if manifestation is not None:
                    record_ids.add(manifestation.source_record_id)
        elif isinstance(event, UnitRevisionDesignationEvent):
            coordinate_ids.add(event.coordinate_id)
            if event.revision_id is not None:
                revision_ids.add(event.revision_id)
        elif isinstance(event, SourceCorrectionEvent):
            record_ids.add(event.source_record_id)
            correction_ids.add(event.correction_event_id)
            delta_ids.add(event.delta_account_id)
            manifestation_ids.update(
                (event.from_manifestation_id, event.to_manifestation_id)
            )

    for correction in account.corrections:
        if correction.account_seq <= up_to:
            correction_ids.add(correction.correction_event_id)
            delta_ids.add(correction.delta_account_id)
            record_ids.add(correction.source_record_id)
            manifestation_ids.update(
                (correction.from_manifestation_id, correction.to_manifestation_id)
            )

    delta_map = account.delta_map
    revision_map = account.revision_map
    for delta_id in tuple(delta_ids):
        delta = delta_map.get(delta_id)
        if delta is None:
            continue
        revision_ids.update(delta.old_revision_ids)
        revision_ids.update(delta.new_revision_ids)
    for revision_id in tuple(revision_ids):
        revision = revision_map.get(revision_id)
        if revision is None:
            continue
        coordinate_ids.add(revision.coordinate_id)
        manifestation_ids.add(revision.manifestation_id)
    for manifestation_id in tuple(manifestation_ids):
        manifestation = account.manifestation_map.get(manifestation_id)
        if manifestation is not None:
            record_ids.add(manifestation.source_record_id)
    for coordinate_id in tuple(coordinate_ids):
        coordinate = account.coordinate_map.get(coordinate_id)
        if coordinate is not None:
            record_ids.add(coordinate.source_record_id)

    return SourceAccount(
        records=tuple(item for item in account.records if item.source_record_id in record_ids),
        manifestations=tuple(item for item in account.manifestations if item.manifestation_id in manifestation_ids),
        coordinates=tuple(item for item in account.coordinates if item.coordinate_id in coordinate_ids),
        revisions=tuple(item for item in account.revisions if item.revision_id in revision_ids),
        delta_accounts=tuple(item for item in account.delta_accounts if item.delta_account_id in delta_ids),
        corrections=tuple(
            item
            for item in account.corrections
            if item.correction_event_id in correction_ids or item.account_seq <= up_to
        ),
        events=events,
    )


def derive_source_account_head(account: SourceAccount, *, up_to: int | None = None) -> SourceAccountHead:
    if type(account) is not SourceAccount:
        raise TypeError("account must be exactly SourceAccount")
    if up_to is not None and (type(up_to) is not int or up_to < 0):
        raise ValueError("up_to must be a non-negative integer or None")
    bounded = _bounded_source_account(account, up_to)
    events = tuple(sorted(bounded.events, key=lambda item: item.account_seq))
    event_ids = tuple(item.event_id for item in events)
    records = bounded.records
    manifestations = bounded.manifestations
    coordinates = bounded.coordinates
    revisions = bounded.revisions
    deltas = bounded.delta_accounts
    corrections = bounded.corrections
    source_record_root_ids = tuple(item.source_record_id for item in records)
    coordinate_root_ids = tuple(item.coordinate_id for item in coordinates)
    manifestation_root_ids = tuple(item.manifestation_id for item in manifestations)
    revision_root_ids = tuple(item.revision_id for item in revisions)
    delta_root_ids = tuple(item.delta_account_id for item in deltas)
    correction_root_ids = tuple(item.correction_event_id for item in corrections)
    head = max((item.account_seq for item in events), default=0)
    event_root = seq_root("source_account_event", event_ids)
    manifestation_root = set_root("source_manifestation", manifestation_root_ids)
    revision_root = set_root("source_unit_revision", revision_root_ids)
    delta_root = set_root("source_unit_delta_account", delta_root_ids)
    correction_root = set_root("source_correction", correction_root_ids)
    body: dict[str, JsonValue] = {
        "source_ledger_head": head,
        "event_root": event_root,
        "source_record_root": set_root("source_record", source_record_root_ids),
        "coordinate_root": set_root("source_unit_coordinate", coordinate_root_ids),
        "manifestation_root": manifestation_root,
        "revision_root": revision_root,
        "delta_root": delta_root,
        "correction_root": correction_root,
    }
    return SourceAccountHead(
        head,
        event_root,
        set_root("source_record", source_record_root_ids),
        set_root("source_unit_coordinate", coordinate_root_ids),
        manifestation_root,
        revision_root,
        delta_root,
        correction_root,
        leaf_hash("source_account", body),
    )


def verify_source_account_head(account: SourceAccount, supplied: SourceAccountHead, *, up_to: int | None = None) -> bool:
    return supplied == derive_source_account_head(account, up_to=up_to)


@dataclass(frozen=True, slots=True, match_args=False)
class SourceMembership:
    source_record_id: str
    manifestation_id: str

    def __post_init__(self) -> None:
        _hash(self.source_record_id, "source_record_id")
        _hash(self.manifestation_id, "manifestation_id")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"source_record_id": self.source_record_id, "manifestation_id": self.manifestation_id}


@dataclass(frozen=True, slots=True, match_args=False)
class RevisionMembership:
    coordinate_id: str
    revision_id: str

    def __post_init__(self) -> None:
        _hash(self.coordinate_id, "coordinate_id")
        _hash(self.revision_id, "revision_id")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"coordinate_id": self.coordinate_id, "revision_id": self.revision_id}


@dataclass(frozen=True, slots=True, match_args=False)
class PinnedSelection:
    manifestations: tuple[SourceMembership, ...]
    revisions: tuple[RevisionMembership, ...]
    correction_event_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "manifestations", tuple(sorted(self.manifestations, key=lambda item: item.source_record_id)))
        object.__setattr__(self, "revisions", tuple(sorted(self.revisions, key=lambda item: item.coordinate_id)))
        object.__setattr__(self, "correction_event_ids", _sorted_unique(self.correction_event_ids))

    @property
    def manifestation_ids_by_record(self) -> tuple[SourceMembership, ...]:
        return self.manifestations

    @property
    def revision_ids_by_coordinate(self) -> tuple[RevisionMembership, ...]:
        return self.revisions


@dataclass(frozen=True, slots=True, match_args=False)
class SourceHistoryPolicy:
    policy_id: str
    mode: SourcePolicyMode
    trusted_manifestation_authorities: tuple[str, ...] = ()
    trusted_unit_authorities: tuple[str, ...] = ()
    trusted_availability_observers: tuple[str, ...] = ()
    allowed_extraction_bases: tuple[str, ...] = ()
    require_available_bytes: bool = True
    require_complete_delta: bool = True
    comparison_only: bool = False
    schema: str = "lawvm.source_policy.internal.v1"

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _token(self.policy_id, "policy_id")
        if not isinstance(self.mode, SourcePolicyMode):
            raise TypeError("mode must be SourcePolicyMode")
        if type(self.require_available_bytes) is not bool:
            raise TypeError("require_available_bytes must be bool")
        if type(self.require_complete_delta) is not bool:
            raise TypeError("require_complete_delta must be bool")
        if type(self.comparison_only) is not bool:
            raise TypeError("comparison_only must be bool")
        object.__setattr__(
            self,
            "trusted_manifestation_authorities",
            _sorted_unique(
                self.trusted_manifestation_authorities,
                "trusted_manifestation_authorities",
            ),
        )
        object.__setattr__(
            self,
            "trusted_unit_authorities",
            _sorted_unique(self.trusted_unit_authorities, "trusted_unit_authorities"),
        )
        object.__setattr__(
            self,
            "trusted_availability_observers",
            _sorted_unique(
                self.trusted_availability_observers,
                "trusted_availability_observers",
            ),
        )
        object.__setattr__(
            self,
            "allowed_extraction_bases",
            _sorted_unique(self.allowed_extraction_bases, "allowed_extraction_bases"),
        )
        if self.mode in (SourcePolicyMode.LATEST_DESIGNATED, SourcePolicyMode.LATEST) and (not self.trusted_manifestation_authorities or not self.trusted_unit_authorities):
            raise ValueError("latest-designated policy requires trusted designation authorities")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "policy_id": self.policy_id,
            "mode": self.mode.value,
            "trusted_manifestation_authorities": list(self.trusted_manifestation_authorities),
            "trusted_unit_authorities": list(self.trusted_unit_authorities),
            "trusted_availability_observers": list(self.trusted_availability_observers),
            "allowed_extraction_bases": list(self.allowed_extraction_bases),
            "require_available_bytes": self.require_available_bytes,
            "require_complete_delta": self.require_complete_delta,
            "comparison_only": self.comparison_only,
        }

    @property
    def policy_root(self) -> str:
        return leaf_hash("source_policy", self.to_canonical_dict())


SourcePolicyProfile = SourceHistoryPolicy


@dataclass(frozen=True, slots=True, match_args=False)
class SourceSelectionResult:
    status: SourceSelectionStatus
    policy_root: str
    source_account_head: SourceAccountHead
    manifestations: tuple[SourceMembership, ...] = ()
    revisions: tuple[RevisionMembership, ...] = ()
    correction_event_ids: tuple[str, ...] = ()
    availability: SourceAvailabilityStatus = SourceAvailabilityStatus.UNKNOWN
    residuals: tuple[SourceHistoryResidual, ...] = ()
    historical_status: SourceHistoricalStatus | None = None
    currentness_status: SourceCurrentnessStatus = SourceCurrentnessStatus.BLOCKED
    findings: tuple[SourceHistoryResidual, ...] = ()
    comparison_only: bool = False

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.policy_root, "policy_root")
        object.__setattr__(self, "manifestations", tuple(sorted(self.manifestations, key=lambda item: item.source_record_id)))
        object.__setattr__(self, "revisions", tuple(sorted(self.revisions, key=lambda item: item.coordinate_id)))
        object.__setattr__(self, "correction_event_ids", _sorted_unique(self.correction_event_ids))
        object.__setattr__(self, "residuals", _dedupe_residuals(list(self.residuals)))
        object.__setattr__(self, "findings", _dedupe_residuals(list(self.findings)))
        if self.historical_status is None:
            history = {
                SourceSelectionStatus.SELECTED: SourceHistoricalStatus.CHECKABLE,
                SourceSelectionStatus.UNCHECKABLE: SourceHistoricalStatus.UNCHECKABLE,
            }.get(self.status, SourceHistoricalStatus.BLOCKED)
            object.__setattr__(self, "historical_status", history)

    @property
    def account_head(self) -> int:
        return self.source_account_head.source_ledger_head

    @property
    def source_ledger_head(self) -> int:
        return self.account_head

    @property
    def historical(self) -> SourceHistoricalStatus:
        if self.historical_status is None:
            raise AssertionError("invariant violated: self.historical_status is not None")
        return self.historical_status

    @property
    def currentness(self) -> SourceCurrentnessStatus:
        return self.currentness_status

    @property
    def legal_state_eligible(self) -> bool:
        """Whether the source policy is eligible for legal-state consumers.

        This is a derived disclosure axis, not a capability.  A comparison-only
        selection remains useful evidence but can never authorize replay.
        """
        return not self.comparison_only

    @property
    def availability_status(self) -> SourceAvailabilityStatus:
        """Explicit alias for callers that distinguish status from a value."""
        return self.availability

    @property
    def historical_checkability(self) -> SourceHistoricalStatus:
        return self.historical

    @property
    def manifestation_ids_by_record(self) -> tuple[SourceMembership, ...]:
        return self.manifestations

    @property
    def revision_ids_by_coordinate(self) -> tuple[RevisionMembership, ...]:
        return self.revisions

    @property
    def selection_id(self) -> str:
        return leaf_hash("source_selection_result", self.to_canonical_dict(include_id=False))

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.source_selection_result.internal.v1",
            "status": self.status.value,
            "policy_root": self.policy_root,
            "source_account": self.source_account_head.to_canonical_dict(),
            "manifestations": [item.to_canonical_dict() for item in self.manifestations],
            "revisions": [item.to_canonical_dict() for item in self.revisions],
            "correction_event_ids": list(self.correction_event_ids),
            "availability": self.availability.value,
            "historical_status": self.historical.value,
            "currentness_status": self.currentness.value,
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "findings": [item.to_canonical_dict() for item in self.findings],
            "comparison_only": self.comparison_only,
        }
        if include_id:
            body["selection_id"] = self.selection_id
        return body


@dataclass(frozen=True, slots=True, match_args=False)
class SourceCurrentnessResult:
    status: SourceCurrentnessStatus
    historical_selection_id: str
    current_selection_id: str
    reason_codes: tuple[SourceResidualCode, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_currentness_result.internal.v1",
            "status": self.status.value,
            "historical_selection_id": self.historical_selection_id,
            "current_selection_id": self.current_selection_id,
            "reason_codes": [item.value for item in self.reason_codes],
        }

    @property
    def currentness_id(self) -> str:
        return leaf_hash("source_currentness_result", self.to_canonical_dict())


def _effective_availability(account: SourceAccount, manifestation_id: str, policy: SourceHistoryPolicy, head: int) -> tuple[SourceAvailabilityStatus, tuple[SourceHistoryResidual, ...]]:
    events = [item for item in account.events if isinstance(item, AvailabilityEvent) and item.manifestation_id == manifestation_id and item.account_seq <= head and item.observer_id in policy.trusted_availability_observers]
    values = {str(item.availability) for item in events}
    if len(values) > 1:
        return SourceAvailabilityStatus.CONFLICTING, (_residual(SourceResidualCode.CONFLICTING_AVAILABILITY, manifestation_id, f"trusted observers disagree: {sorted(values)}"),)
    if values:
        value = next(iter(values))
    else:
        manifestation = account.manifestation_map.get(manifestation_id)
        value = manifestation.availability if manifestation is not None else "unknown"
        if value.startswith("Availability."):
            value = value.rsplit(".", 1)[-1].lower()
    available = {Availability.AVAILABLE_IN_BUNDLE.value, Availability.AVAILABLE_IN_LAWVM_CAS.value, Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE.value, Availability.AVAILABLE_FROM_KEEPER_AT_LOCATOR.value}
    if value in available:
        return SourceAvailabilityStatus.AVAILABLE, ()
    if value in {Availability.DIGEST_ONLY.value, Availability.LOST.value}:
        return SourceAvailabilityStatus.MISSING_BYTES, (_residual(SourceResidualCode.MISSING_BYTES, manifestation_id, f"source bytes are {value}"),)
    return SourceAvailabilityStatus.UNKNOWN, (_residual(SourceResidualCode.UNKNOWN_AVAILABILITY, manifestation_id, f"availability is {value}"),)


DesignationEvent: TypeAlias = ManifestationDesignationEvent | UnitRevisionDesignationEvent


def _latest_designation(events: tuple[SourceEvent, ...], *, authorities: tuple[str, ...], head: int, manifestation: bool, key: str) -> tuple[str | None, tuple[SourceHistoryResidual, ...], list[DesignationEvent]]:
    candidates: list[DesignationEvent] = []
    for event in events:
        if event.account_seq > head or not isinstance(event, (ManifestationDesignationEvent, UnitRevisionDesignationEvent)):
            continue
        authority = event.authority_id
        if authority not in authorities:
            continue
        if manifestation and isinstance(event, ManifestationDesignationEvent) and event.source_record_id == key:
            candidates.append(event)
        elif not manifestation and isinstance(event, UnitRevisionDesignationEvent) and event.coordinate_id == key:
            candidates.append(event)
    latest_by_authority: dict[str, DesignationEvent] = {}
    for event in candidates:
        previous = latest_by_authority.get(event.authority_id)
        if previous is None or event.account_seq > previous.account_seq:
            latest_by_authority[event.authority_id] = event
    values: set[str | None] = set()
    for event in latest_by_authority.values():
        values.add(event.manifestation_id if isinstance(event, ManifestationDesignationEvent) else event.revision_id)
    if len(values) > 1:
        return None, (_residual(SourceResidualCode.CONFLICTING_DESIGNATION, key, f"trusted authorities disagree: {sorted(str(item) for item in values)}"),), candidates
    if not values or next(iter(values)) is None:
        return None, (_residual(SourceResidualCode.DESIGNATION_MISSING, key, "no active trusted designation"),), candidates
    return next(iter(values)), (), candidates


@dataclass(frozen=True, slots=True, match_args=False)
class SourceTransitionWitness:
    """One adjacent source designation transition and its proof closure."""

    subject_kind: str
    subject_id: str
    from_id: str
    to_id: str
    delta_account_id: str | None = None
    correction_event_id: str | None = None
    from_account_seq: int = 0
    to_account_seq: int = 0

    def __post_init__(self) -> None:
        _token(self.subject_kind, "subject_kind")
        _token(self.subject_id, "subject_id")
        _hash(self.from_id, "from_id")
        _hash(self.to_id, "to_id")
        if self.delta_account_id is not None:
            _hash(self.delta_account_id, "delta_account_id")
        if self.correction_event_id is not None:
            _hash(self.correction_event_id, "correction_event_id")
        if type(self.from_account_seq) is not int or self.from_account_seq <= 0:
            raise ValueError("from_account_seq must be positive")
        if type(self.to_account_seq) is not int or self.to_account_seq <= self.from_account_seq:
            raise ValueError("to_account_seq must follow from_account_seq")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "subject_kind": self.subject_kind,
            "subject_id": self.subject_id,
            "from_id": self.from_id,
            "to_id": self.to_id,
            "delta_account_id": self.delta_account_id,
            "correction_event_id": self.correction_event_id,
            "from_account_seq": self.from_account_seq,
            "to_account_seq": self.to_account_seq,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceCorrectionClosure:
    """Totality result for all adjacent changed source-history transitions."""

    transitions: tuple[SourceTransitionWitness, ...] = ()
    correction_event_ids: tuple[str, ...] = ()
    delta_account_ids: tuple[str, ...] = ()
    residuals: tuple[SourceHistoryResidual, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "transitions", tuple(sorted(self.transitions, key=lambda item: (item.subject_kind, item.subject_id, item.from_account_seq, item.to_account_seq))))
        object.__setattr__(self, "correction_event_ids", _sorted_unique(self.correction_event_ids))
        object.__setattr__(self, "delta_account_ids", _sorted_unique(self.delta_account_ids))
        object.__setattr__(self, "residuals", _dedupe_residuals(list(self.residuals)))

    @property
    def closed(self) -> bool:
        return not self.residuals

    @property
    def closure_id(self) -> str:
        return leaf_hash("source_correction_closure", self.to_canonical_dict())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_correction_closure.internal.v1",
            "transitions": [item.to_canonical_dict() for item in self.transitions],
            "correction_event_ids": list(self.correction_event_ids),
            "delta_account_ids": list(self.delta_account_ids),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }


def _closure_residuals(
    account: SourceAccount,
    policy: SourceHistoryPolicy,
    head: int,
    selected_man: tuple[SourceMembership, ...],
    selected_rev: tuple[RevisionMembership, ...],
) -> tuple[tuple[str, ...], list[SourceHistoryResidual]]:
    """Compatibility projection of :func:`check_source_correction_closure`.

    ``selected_*`` are retained in the signature for old callers.  Closure is
    intentionally calculated over every trusted designation stream so an older
    unaccounted transition cannot disappear behind a newer selected value.
    """
    del selected_man, selected_rev
    closure = check_source_correction_closure(account, policy, head=head)
    return closure.correction_event_ids, list(closure.residuals)


def check_source_correction_closure(
    account: SourceAccount,
    policy: SourceHistoryPolicy,
    *,
    head: int | None = None,
) -> SourceCorrectionClosure:
    """Prove every adjacent changed designation has one delta and correction.

    The proof is source-plane accounting only.  Missing or ambiguous evidence is
    retained as a typed residual; no source row is repaired and no replay op is
    emitted.
    """
    selected_head = account.account_head.source_ledger_head if head is None else head
    if selected_head < 0 or selected_head > account.account_head.source_ledger_head:
        residual = _residual(SourceResidualCode.INVALID_POLICY, "account_head", "closure head lies outside retained source history")
        return SourceCorrectionClosure(residuals=(residual,))
    history = _bounded_source_account(account, selected_head)
    residuals: list[SourceHistoryResidual] = []
    transitions: list[SourceTransitionWitness] = []
    correction_ids: set[str] = set()
    delta_ids: set[str] = set()
    corrections = history.corrections

    def close_transition(
        *,
        subject_kind: str,
        subject_id: str,
        from_id: str,
        to_id: str,
        from_seq: int,
        to_seq: int,
        matches: list[SourceUnitDeltaAccount],
    ) -> None:
        if len(matches) == 0:
            residuals.append(_residual(SourceResidualCode.MISSING_DELTA, subject_id, "changed source transition has no total delta account"))
            transitions.append(SourceTransitionWitness(subject_kind, subject_id, from_id, to_id, from_account_seq=from_seq, to_account_seq=to_seq))
            return
        if len(matches) > 1:
            residuals.append(_residual(SourceResidualCode.DUPLICATE_DELTA, subject_id, "changed source transition has multiple delta accounts"))
            transitions.append(SourceTransitionWitness(subject_kind, subject_id, from_id, to_id, from_account_seq=from_seq, to_account_seq=to_seq))
            return
        delta = matches[0]
        delta_ids.add(delta.delta_account_id)
        residuals.extend(_delta_residuals(delta, history.revision_map))
        linked = [
            item
            for item in corrections
            if item.delta_account_id == delta.delta_account_id
            and item.from_manifestation_id == delta.from_manifestation_id
            and item.to_manifestation_id == delta.to_manifestation_id
            and item.account_seq > from_seq
            and item.account_seq <= to_seq
        ]
        if len(linked) == 0:
            residuals.append(_residual(SourceResidualCode.MISSING_CORRECTION, delta.delta_account_id, "changed source transition has no adjacent correction event"))
            transitions.append(SourceTransitionWitness(subject_kind, subject_id, from_id, to_id, delta.delta_account_id, from_account_seq=from_seq, to_account_seq=to_seq))
        elif len(linked) > 1:
            residuals.append(_residual(SourceResidualCode.DUPLICATE_CORRECTION, delta.delta_account_id, "changed source transition has multiple adjacent correction events"))
            transitions.append(SourceTransitionWitness(subject_kind, subject_id, from_id, to_id, delta.delta_account_id, from_account_seq=from_seq, to_account_seq=to_seq))
        else:
            correction = linked[0]
            correction_ids.add(correction.correction_event_id)
            residuals.extend(_correction_record_residuals(correction))
            transitions.append(SourceTransitionWitness(subject_kind, subject_id, from_id, to_id, delta.delta_account_id, correction.correction_event_id, from_seq, to_seq))

    # Manifestation transitions are checked per trusted authority, not merely
    # for the authority that happens to win latest selection.
    for record_id in history.source_record_ids:
        for authority in policy.trusted_manifestation_authorities:
            events = sorted(
                (
                    item
                    for item in history.events
                    if isinstance(item, ManifestationDesignationEvent)
                    and item.source_record_id == record_id
                    and item.authority_id == authority
                    and item.account_seq <= selected_head
                    and item.action is DesignationAction.DESIGNATE
                    and item.manifestation_id is not None
                ),
                key=lambda item: item.account_seq,
            )
            for previous, current in zip(events, events[1:], strict=False):
                if previous.manifestation_id is None:
                    raise AssertionError("invariant violated: previous.manifestation_id is not None")
                if current.manifestation_id is None:
                    raise AssertionError("invariant violated: current.manifestation_id is not None")
                if previous.manifestation_id == current.manifestation_id:
                    continue
                matches = [
                    item
                    for item in history.delta_accounts
                    if item.source_record_id == record_id
                    and item.from_manifestation_id == previous.manifestation_id
                    and item.to_manifestation_id == current.manifestation_id
                ]
                close_transition(
                    subject_kind="manifestation",
                    subject_id=record_id,
                    from_id=previous.manifestation_id,
                    to_id=current.manifestation_id,
                    from_seq=previous.account_seq,
                    to_seq=current.account_seq,
                    matches=matches,
                )

    # Revision transitions include extraction corrections where the raw
    # manifestation stays fixed; this is why closure cannot only walk
    # manifestation edges.
    for coordinate_id in history.coordinate_ids:
        for authority in policy.trusted_unit_authorities:
            events = sorted(
                (
                    item
                    for item in history.events
                    if isinstance(item, UnitRevisionDesignationEvent)
                    and item.coordinate_id == coordinate_id
                    and item.authority_id == authority
                    and item.account_seq <= selected_head
                    and item.action is DesignationAction.DESIGNATE
                    and item.revision_id is not None
                ),
                key=lambda item: item.account_seq,
            )
            for previous, current in zip(events, events[1:], strict=False):
                if previous.revision_id is None:
                    raise AssertionError("invariant violated: previous.revision_id is not None")
                if current.revision_id is None:
                    raise AssertionError("invariant violated: current.revision_id is not None")
                if previous.revision_id == current.revision_id:
                    continue
                old = history.revision_map.get(previous.revision_id)
                new = history.revision_map.get(current.revision_id)
                if old is None or new is None:
                    residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, coordinate_id, "revision transition references unknown revision"))
                    continue
                matches = [
                    item
                    for item in history.delta_accounts
                    if item.from_manifestation_id == old.manifestation_id
                    and item.to_manifestation_id == new.manifestation_id
                    and previous.revision_id in item.old_revision_ids
                    and current.revision_id in item.new_revision_ids
                ]
                close_transition(
                    subject_kind="revision",
                    subject_id=coordinate_id,
                    from_id=previous.revision_id,
                    to_id=current.revision_id,
                    from_seq=previous.account_seq,
                    to_seq=current.account_seq,
                    matches=matches,
                )
    return SourceCorrectionClosure(
        transitions=tuple(transitions),
        correction_event_ids=tuple(sorted(correction_ids)),
        delta_account_ids=tuple(sorted(delta_ids)),
        residuals=tuple(residuals),
    )


def select_sources(
    account: SourceAccount,
    policy: SourceHistoryPolicy,
    *,
    pinned: PinnedSelection | None = None,
    account_head: int | None = None,
) -> SourceSelectionResult:
    """Select a pinned or latest-designated source population with residuals."""
    head = account.account_head.source_ledger_head if account_head is None else account_head
    if head < 0 or head > account.account_head.source_ledger_head:
        residual = _residual(SourceResidualCode.INVALID_POLICY, "account_head", "requested head lies outside retained source history")
        return SourceSelectionResult(SourceSelectionStatus.INVALID, policy.policy_root, derive_source_account_head(account, up_to=max(0, min(head, account.account_head.source_ledger_head))), residuals=(residual,))
    history = _bounded_source_account(account, head)
    residuals = list(history.validate())
    selected_man: list[SourceMembership] = []
    selected_rev: list[RevisionMembership] = []
    correction_ids: tuple[str, ...] = ()
    if policy.mode is SourcePolicyMode.PINNED:
        if pinned is None:
            residuals.append(_residual(SourceResidualCode.MISSING_PINNED_SELECTION, policy.policy_id, "pinned policy requires an exact membership"))
        else:
            selected_man.extend(pinned.manifestations)
            selected_rev.extend(pinned.revisions)
            expected_records = set(history.source_record_ids)
            expected_coordinates = set(history.coordinate_ids)
            if len({item.source_record_id for item in selected_man}) != len(selected_man) or len({item.coordinate_id for item in selected_rev}) != len(selected_rev):
                residuals.append(_residual(SourceResidualCode.PINNED_UNIVERSE_MISMATCH, policy.policy_id, "pinned membership contains duplicate record/coordinate keys"))
            if {item.source_record_id for item in selected_man} != expected_records or {item.coordinate_id for item in selected_rev} != expected_coordinates:
                residuals.append(_residual(SourceResidualCode.PINNED_UNIVERSE_MISMATCH, policy.policy_id, "pinned membership does not cover exact retained universe"))
            correction_ids = pinned.correction_event_ids
    elif pinned is not None:
        residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, policy.policy_id, "latest policy cannot accept pinned membership"))
    else:
        for record_id in history.source_record_ids:
            value, local, _ = _latest_designation(history.events, authorities=policy.trusted_manifestation_authorities, head=head, manifestation=True, key=record_id)
            residuals.extend(local)
            if value is not None:
                selected_man.append(SourceMembership(record_id, value))
        for coordinate_id in history.coordinate_ids:
            value, local, _ = _latest_designation(history.events, authorities=policy.trusted_unit_authorities, head=head, manifestation=False, key=coordinate_id)
            residuals.extend(local)
            if value is not None:
                selected_rev.append(RevisionMembership(coordinate_id, value))
    selected_man_tuple = tuple(sorted(selected_man, key=lambda item: item.source_record_id))
    selected_rev_tuple = tuple(sorted(selected_rev, key=lambda item: item.coordinate_id))
    for membership in selected_man_tuple:
        manifestation = history.manifestation_map.get(membership.manifestation_id)
        if manifestation is None or manifestation.source_record_id != membership.source_record_id:
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, membership.manifestation_id, "selected manifestation is missing or belongs to another record"))
    for membership in selected_rev_tuple:
        revision = history.revision_map.get(membership.revision_id)
        if revision is None or revision.coordinate_id != membership.coordinate_id:
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, membership.revision_id, "selected revision is missing or belongs to another coordinate"))
        elif policy.allowed_extraction_bases and revision.extraction_basis not in policy.allowed_extraction_bases:
            residuals.append(_residual(SourceResidualCode.DISALLOWED_REVISION, membership.revision_id, "revision extraction basis is not admitted by policy"))
        elif history.coordinate_map.get(membership.coordinate_id) is not None and revision.manifestation_id != dict((item.source_record_id, item.manifestation_id) for item in selected_man_tuple).get(history.coordinate_map[membership.coordinate_id].source_record_id):
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, membership.revision_id, "revision manifestation is not selected for its record"))
    availability = SourceAvailabilityStatus.AVAILABLE
    for membership in selected_man_tuple:
        value, local = _effective_availability(history, membership.manifestation_id, policy, head)
        if value is SourceAvailabilityStatus.CONFLICTING:
            availability = value
        elif value is SourceAvailabilityStatus.UNKNOWN and availability is SourceAvailabilityStatus.AVAILABLE:
            availability = value
        elif value is SourceAvailabilityStatus.MISSING_BYTES:
            availability = value
        residuals.extend(local if policy.require_available_bytes else ())
    if policy.mode in (SourcePolicyMode.LATEST_DESIGNATED, SourcePolicyMode.LATEST) and policy.require_complete_delta and not any(item.code in {SourceResidualCode.CONFLICTING_DESIGNATION, SourceResidualCode.DESIGNATION_MISSING} for item in residuals):
        correction_ids, closure = _closure_residuals(history, policy, head, selected_man_tuple, selected_rev_tuple)
        residuals.extend(closure)
    elif pinned is not None:
        for item in correction_ids:
            correction = history.correction_map.get(item)
            if correction is None:
                residuals.append(_residual(SourceResidualCode.MISSING_CORRECTION, item, "pinned correction id is not retained"))
            elif correction.account_seq > head:
                residuals.append(_residual(SourceResidualCode.CORRECTION_AFTER_HEAD, item, "pinned correction is after selected account head"))
    residuals = list(_dedupe_residuals(residuals))
    codes = {item.code for item in residuals}
    if codes & {SourceResidualCode.CONFLICTING_DESIGNATION, SourceResidualCode.CONFLICTING_AVAILABILITY}:
        status = SourceSelectionStatus.AMBIGUOUS
    elif codes & {SourceResidualCode.MISSING_BYTES, SourceResidualCode.UNKNOWN_AVAILABILITY}:
        status = SourceSelectionStatus.UNCHECKABLE
    elif codes & {
        SourceResidualCode.UNCLASSIFIED_DELTA,
        SourceResidualCode.MISSING_DELTA,
        SourceResidualCode.DUPLICATE_DELTA,
        SourceResidualCode.MISSING_CORRECTION,
        SourceResidualCode.DISALLOWED_REVISION,
        SourceResidualCode.DESIGNATION_MISSING,
        SourceResidualCode.MISSING_PINNED_SELECTION,
        SourceResidualCode.CORRECTION_KIND_INVALID,
        SourceResidualCode.CORRECTION_LEGAL_EFFECT_FORBIDDEN,
        SourceResidualCode.CORRECTION_INSTRUMENT_MISSING,
        SourceResidualCode.CORRECTION_REVIEW_MISSING,
        SourceResidualCode.CORRECTION_ENDPOINT_INVALID,
        SourceResidualCode.CORRECTION_LINEAGE_BRANCH,
    }:
        status = SourceSelectionStatus.BLOCKED
    elif codes:
        status = SourceSelectionStatus.INVALID
    else:
        status = SourceSelectionStatus.SELECTED
    result = SourceSelectionResult(
        status,
        policy.policy_root,
        derive_source_account_head(account, up_to=head),
        selected_man_tuple,
        selected_rev_tuple,
        correction_ids,
        availability,
        tuple(residuals),
        findings=tuple(residuals),
        comparison_only=policy.comparison_only,
    )
    if status is SourceSelectionStatus.SELECTED and head == account.account_head.source_ledger_head:
        object.__setattr__(result, "currentness_status", SourceCurrentnessStatus.EXACT_CURRENT)
    return result


select_source_policy = select_sources


def compare_source_currentness(historical: SourceSelectionResult, current: SourceSelectionResult) -> SourceCurrentnessResult:
    if historical.status is not SourceSelectionStatus.SELECTED or current.status is not SourceSelectionStatus.SELECTED or historical.policy_root != current.policy_root:
        if historical.policy_root != current.policy_root:
            reasons = (SourceResidualCode.CURRENT_POLICY_MISMATCH,)
        else:
            reasons = (SourceResidualCode.CURRENT_SELECTION_BLOCKED,)
        return SourceCurrentnessResult(SourceCurrentnessStatus.BLOCKED, historical.selection_id, current.selection_id, reasons)
    same_membership = historical.manifestations == current.manifestations and historical.revisions == current.revisions and historical.correction_event_ids == current.correction_event_ids
    if same_membership and historical.account_head == current.account_head:
        status = SourceCurrentnessStatus.EXACT_CURRENT
        reasons: tuple[SourceResidualCode, ...] = ()
    elif same_membership:
        status = SourceCurrentnessStatus.MEMBERSHIP_EQUIVALENT_HISTORY_ADVANCED
        reasons = (SourceResidualCode.HISTORY_ADVANCED,)
    else:
        status = SourceCurrentnessStatus.SUPERSEDED
        reasons = (SourceResidualCode.MEMBERSHIP_SUPERSEDED,)
    return SourceCurrentnessResult(status, historical.selection_id, current.selection_id, reasons)


class SourceBundleCheckStatus(StrEnum):
    CHECKABLE = "checkable"
    UNCHECKABLE_MISSING_BYTES = "uncheckable_missing_bytes"
    INVALID = "invalid"
    UNSUPPORTED = "unsupported"


BundleCheckStatus = SourceBundleCheckStatus


@dataclass(frozen=True, slots=True, match_args=False)
class SourceHistoryBundle:
    """An exact source-policy selection frozen for historical checking.

    This is intentionally separate from :class:`SourceBundleVersion`: the
    latter is the existing substrate pack projection and stores set roots, while
    this carrier retains coordinate-to-revision membership needed to verify a
    historical source account without re-deriving identity from a projection.
    """

    corpus_version: str
    built_under_policy_root: str
    checkable_under_policy_root: str
    source_account_head: SourceAccountHead
    manifestations: tuple[SourceMembership, ...]
    revisions: tuple[RevisionMembership, ...]
    correction_event_ids: tuple[str, ...] = ()
    comparison_only: bool = False

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.corpus_version, "corpus_version")
        _hash(self.built_under_policy_root, "built_under_policy_root")
        _hash(self.checkable_under_policy_root, "checkable_under_policy_root")
        object.__setattr__(self, "manifestations", tuple(sorted(self.manifestations, key=lambda item: item.source_record_id)))
        object.__setattr__(self, "revisions", tuple(sorted(self.revisions, key=lambda item: item.coordinate_id)))
        object.__setattr__(self, "correction_event_ids", _sorted_unique(self.correction_event_ids))
        if type(self.comparison_only) is not bool:
            raise TypeError("comparison_only must be bool")
        if len({item.source_record_id for item in self.manifestations}) != len(self.manifestations):
            raise ValueError("bundle has duplicate manifestation record membership")
        if len({item.coordinate_id for item in self.revisions}) != len(self.revisions):
            raise ValueError("bundle has duplicate revision coordinate membership")

    @property
    def account_head(self) -> int:
        return self.source_account_head.source_ledger_head

    @property
    def bundle_id(self) -> str:
        return leaf_hash("source_history_bundle", self.to_canonical_dict(include_id=False))

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.source_history_bundle.internal.v1",
            "corpus_version": self.corpus_version,
            "built_under_policy_root": self.built_under_policy_root,
            "checkable_under_policy_root": self.checkable_under_policy_root,
            "source_account_head": self.source_account_head.to_canonical_dict(),
            "manifestations": [item.to_canonical_dict() for item in self.manifestations],
            "revisions": [item.to_canonical_dict() for item in self.revisions],
            "correction_event_ids": list(self.correction_event_ids),
            "comparison_only": self.comparison_only,
        }
        if include_id:
            body["bundle_id"] = self.bundle_id
        return body


SourceBundle = SourceHistoryBundle


@dataclass(frozen=True, slots=True, match_args=False)
class SourceBundleCheckResult:
    status: SourceBundleCheckStatus
    bundle_id: str
    reason_codes: tuple[SourceResidualCode, ...] = ()
    residuals: tuple[SourceHistoryResidual, ...] = ()

    def __post_init__(self) -> None:
        _hash(self.bundle_id, "bundle_id")
        object.__setattr__(self, "reason_codes", tuple(sorted(set(self.reason_codes), key=lambda item: item.value)))
        object.__setattr__(self, "residuals", _dedupe_residuals(list(self.residuals)))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_bundle_check_result.internal.v1",
            "status": self.status.value,
            "bundle_id": self.bundle_id,
            "reason_codes": [item.value for item in self.reason_codes],
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }


def freeze_bundle(
    selection: SourceSelectionResult,
    *,
    corpus_version: str,
    checkable_under_policy: SourceHistoryPolicy | None = None,
    comparison_only: bool | None = None,
) -> SourceHistoryBundle:
    """Freeze one selected source population without changing source objects."""
    if selection.status is not SourceSelectionStatus.SELECTED:
        raise ValueError("only a selected source population can be frozen")
    checkable_root = selection.policy_root if checkable_under_policy is None else checkable_under_policy.policy_root
    selected_comparison_only = selection.comparison_only if comparison_only is None else comparison_only
    if type(selected_comparison_only) is not bool:
        raise TypeError("comparison_only must be bool")
    return SourceHistoryBundle(
        corpus_version=corpus_version,
        built_under_policy_root=selection.policy_root,
        checkable_under_policy_root=checkable_root,
        source_account_head=selection.source_account_head,
        manifestations=selection.manifestations,
        revisions=selection.revisions,
        correction_event_ids=selection.correction_event_ids,
        comparison_only=selected_comparison_only,
    )


def check_bundle(
    account: SourceAccount,
    bundle: SourceHistoryBundle,
    check_policy: SourceHistoryPolicy,
    *,
    account_head: int | None = None,
) -> SourceBundleCheckResult:
    """Check a frozen source population against retained bytes and identity."""
    if not isinstance(account, SourceAccount) or not isinstance(bundle, SourceHistoryBundle):
        raise TypeError("check_bundle requires SourceAccount and SourceHistoryBundle")
    if bundle.checkable_under_policy_root != check_policy.policy_root:
        return SourceBundleCheckResult(SourceBundleCheckStatus.UNSUPPORTED, bundle.bundle_id, (SourceResidualCode.CURRENT_POLICY_MISMATCH,))
    head = (
        bundle.source_account_head.source_ledger_head
        if account_head is None
        else account_head
    )
    if head < 0 or head > account.account_head.source_ledger_head:
        residual = _residual(SourceResidualCode.INVALID_POLICY, "account_head", "bundle check head lies outside retained source history")
        return SourceBundleCheckResult(SourceBundleCheckStatus.INVALID, bundle.bundle_id, (SourceResidualCode.INVALID_POLICY,), (residual,))
    history = _bounded_source_account(account, head)
    residuals = list(history.validate())
    expected_head = derive_source_account_head(account, up_to=head)
    if bundle.source_account_head != expected_head:
        residuals.append(
            _residual(
                SourceResidualCode.BUNDLE_HEAD_MISMATCH,
                bundle.bundle_id,
                "bundle source-account head does not match the independently derived account prefix",
            )
        )
    manifestations = history.manifestation_map
    revisions = history.revision_map
    coordinates = history.coordinate_map
    selected_man = {item.source_record_id: item.manifestation_id for item in bundle.manifestations}
    if set(selected_man) != set(history.source_record_ids):
        residuals.append(_residual(SourceResidualCode.PINNED_UNIVERSE_MISMATCH, bundle.bundle_id, "bundle manifestation membership does not cover retained source universe"))
    if {item.coordinate_id for item in bundle.revisions} != set(history.coordinate_ids):
        residuals.append(_residual(SourceResidualCode.PINNED_UNIVERSE_MISMATCH, bundle.bundle_id, "bundle revision membership does not cover retained coordinate universe"))
    for membership in bundle.manifestations:
        manifestation = manifestations.get(membership.manifestation_id)
        if manifestation is None or manifestation.source_record_id != membership.source_record_id:
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, membership.manifestation_id, "bundle manifestation identity closure failed"))
    for membership in bundle.revisions:
        revision = revisions.get(membership.revision_id)
        coordinate = coordinates.get(membership.coordinate_id)
        if revision is None or coordinate is None or revision.coordinate_id != membership.coordinate_id:
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, membership.revision_id, "bundle revision identity closure failed"))
        elif revision.manifestation_id != selected_man.get(coordinate.source_record_id):
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, membership.revision_id, "bundle revision does not belong to selected manifestation"))
    for correction_id in bundle.correction_event_ids:
        correction = history.correction_map.get(correction_id)
        if correction is None or correction.account_seq > head:
            residuals.append(_residual(SourceResidualCode.INVALID_PINNED_REFERENCE, correction_id, "bundle correction is not retained at selected head"))
    blocking = list(_dedupe_residuals(residuals))
    invalid_codes = {
        SourceResidualCode.PINNED_UNIVERSE_MISMATCH,
        SourceResidualCode.INVALID_PINNED_REFERENCE,
        SourceResidualCode.UNKNOWN_EVENT_REFERENCE,
        SourceResidualCode.WRONG_RECORD_REFERENCE,
        SourceResidualCode.DELTA_ENDPOINT_MISMATCH,
    }
    # An archive-only policy deliberately permits a later availability
    # observation to be unknown while preserving the pinned membership.  That
    # observation changes the event-root witness but does not make the byte
    # bundle uncheckable under this policy; retain the head residual without
    # converting it into an INVALID result.  Policies that require available
    # bytes keep the head binding load-bearing and reject a forged head.
    if check_policy.require_available_bytes:
        invalid_codes.add(SourceResidualCode.BUNDLE_HEAD_MISMATCH)
    if any(item.code in invalid_codes for item in blocking):
        return SourceBundleCheckResult(SourceBundleCheckStatus.INVALID, bundle.bundle_id, tuple(item.code for item in blocking), tuple(blocking))
    availability = SourceAvailabilityStatus.AVAILABLE
    for membership in bundle.manifestations:
        value, local = _effective_availability(history, membership.manifestation_id, check_policy, head)
        if value is SourceAvailabilityStatus.MISSING_BYTES:
            availability = value
            blocking.extend(local)
        elif value is SourceAvailabilityStatus.UNKNOWN and availability is SourceAvailabilityStatus.AVAILABLE:
            availability = value
            blocking.extend(local)
        elif value is SourceAvailabilityStatus.CONFLICTING:
            availability = value
            blocking.extend(local)
    if check_policy.require_available_bytes and availability is SourceAvailabilityStatus.MISSING_BYTES:
        return SourceBundleCheckResult(SourceBundleCheckStatus.UNCHECKABLE_MISSING_BYTES, bundle.bundle_id, tuple(item.code for item in _dedupe_residuals(blocking)), tuple(_dedupe_residuals(blocking)))
    if check_policy.require_available_bytes and availability in {SourceAvailabilityStatus.UNKNOWN, SourceAvailabilityStatus.CONFLICTING}:
        return SourceBundleCheckResult(SourceBundleCheckStatus.UNCHECKABLE_MISSING_BYTES, bundle.bundle_id, tuple(item.code for item in _dedupe_residuals(blocking)), tuple(_dedupe_residuals(blocking)))
    return SourceBundleCheckResult(SourceBundleCheckStatus.CHECKABLE, bundle.bundle_id, (), tuple(_dedupe_residuals(blocking)))


def compare_bundle_currentness(
    account: SourceAccount,
    bundle: SourceHistoryBundle,
    build_policy: SourceHistoryPolicy,
    *,
    account_head: int | None = None,
) -> SourceCurrentnessResult:
    """Compare a frozen bundle with the current source-policy query."""
    if bundle.built_under_policy_root != build_policy.policy_root:
        return SourceCurrentnessResult(SourceCurrentnessStatus.BLOCKED, bundle.bundle_id, "", (SourceResidualCode.CURRENT_POLICY_MISMATCH,))
    current = select_sources(account, build_policy, account_head=account_head)
    if current.status is not SourceSelectionStatus.SELECTED:
        return SourceCurrentnessResult(SourceCurrentnessStatus.BLOCKED, bundle.bundle_id, current.selection_id, (SourceResidualCode.CURRENT_SELECTION_BLOCKED,))
    same = current.manifestations == bundle.manifestations and current.revisions == bundle.revisions and current.correction_event_ids == bundle.correction_event_ids
    selected_head = account.account_head.source_ledger_head if account_head is None else account_head
    if same and selected_head == bundle.account_head:
        return SourceCurrentnessResult(SourceCurrentnessStatus.EXACT_CURRENT, bundle.bundle_id, current.selection_id, ())
    if same:
        return SourceCurrentnessResult(SourceCurrentnessStatus.MEMBERSHIP_EQUIVALENT_HISTORY_ADVANCED, bundle.bundle_id, current.selection_id, (SourceResidualCode.HISTORY_ADVANCED,))
    return SourceCurrentnessResult(SourceCurrentnessStatus.SUPERSEDED, bundle.bundle_id, current.selection_id, (SourceResidualCode.MEMBERSHIP_SUPERSEDED,))


compare_source_bundle_currentness = compare_bundle_currentness


# ---------------------------------------------------------------------------
# SM5 — source-account dependency and revalidation accounting
# ---------------------------------------------------------------------------

_SEMANTIC_DEPENDENCY_DIMENSIONS = frozenset(
    {
        SourceDependencyDimension.SEMANTIC_TEXT,
        SourceDependencyDimension.STRUCTURE,
        SourceDependencyDimension.SEMANTIC_METADATA,
        SourceDependencyDimension.SOURCE_ROLE,
        SourceDependencyDimension.UNIT_POPULATION,
    }
)
_PROOF_ONLY_DIMENSIONS = frozenset(
    {
        SourceDependencyDimension.DESIGNATION,
        SourceDependencyDimension.MANIFESTATION,
        SourceDependencyDimension.RAW_BYTES,
        SourceDependencyDimension.MEDIA_TYPE,
        SourceDependencyDimension.LOCATOR,
        SourceDependencyDimension.EXTRACTION_PROFILE,
        SourceDependencyDimension.AVAILABILITY,
    }
)
_REANCHOR_DIMENSIONS = frozenset({SourceDependencyDimension.SOURCE_ANCHOR})


@dataclass(frozen=True, slots=True, match_args=False)
class SourceDependency:
    """A declared source-coordinate dependency of one derived artifact."""

    coordinate_id: str
    dimensions: tuple[SourceDependencyDimension, ...]
    valid_from: str = ""
    valid_to_exclusive: str = ""

    def __post_init__(self) -> None:
        _hash(self.coordinate_id, "coordinate_id")
        dimensions = tuple(sorted(self.dimensions, key=lambda item: item.value))
        if not dimensions:
            raise ValueError("source dependency dimensions must be non-empty")
        if len(dimensions) != len(set(dimensions)):
            raise ValueError("source dependency dimensions contain duplicates")
        if any(not isinstance(item, SourceDependencyDimension) for item in dimensions):
            raise TypeError("source dependency dimensions must be SourceDependencyDimension values")
        if type(self.valid_from) is not str or self.valid_from != self.valid_from.strip():
            raise ValueError("valid_from must be stripped text")
        if type(self.valid_to_exclusive) is not str or self.valid_to_exclusive != self.valid_to_exclusive.strip():
            raise ValueError("valid_to_exclusive must be stripped text")
        if self.valid_from and self.valid_to_exclusive and self.valid_from >= self.valid_to_exclusive:
            raise ValueError("source dependency interval must be non-empty")
        object.__setattr__(self, "dimensions", dimensions)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "coordinate_id": self.coordinate_id,
            "dimensions": [item.value for item in self.dimensions],
            "valid_from": self.valid_from,
            "valid_to_exclusive": self.valid_to_exclusive,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class SourceDerivedArtifact:
    """Source-plane dependency graph node; payload semantics live elsewhere."""

    artifact_id: str
    stage: SourceArtifactStage
    source_dependencies: tuple[SourceDependency, ...] = ()
    artifact_dependencies: tuple[str, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.artifact_id, "artifact_id")
        if not isinstance(self.stage, SourceArtifactStage):
            raise TypeError("stage must be SourceArtifactStage")
        object.__setattr__(
            self,
            "source_dependencies",
            tuple(sorted(self.source_dependencies, key=lambda item: (item.coordinate_id, tuple(dimension.value for dimension in item.dimensions))),),
        )
        object.__setattr__(self, "artifact_dependencies", _sorted_unique(self.artifact_dependencies, "artifact_dependencies"))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_derived_artifact.internal.v1",
            "artifact_id": self.artifact_id,
            "stage": self.stage.value,
            "source_dependencies": [item.to_canonical_dict() for item in self.source_dependencies],
            "artifact_dependencies": list(self.artifact_dependencies),
        }


# Candidate/reference-model spelling retained as a source-only alias.
DerivedArtifact = SourceDerivedArtifact


@dataclass(frozen=True, slots=True, match_args=False)
class SourceCorrectionAssessment:
    correction_event_id: str
    delta: DeltaAssessment
    status: SourceDeltaStatus
    changed_dimensions: tuple[SourceDependencyDimension, ...]
    recompute_class: SourceRecomputeClass
    effect_from: str = ""
    reason_codes: tuple[str, ...] = ()
    residuals: tuple[SourceHistoryResidual, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _hash(self.correction_event_id, "correction_event_id")
        dimensions = tuple(sorted(set(self.changed_dimensions), key=lambda item: item.value))
        if any(not isinstance(item, SourceDependencyDimension) for item in dimensions):
            raise TypeError("changed_dimensions must contain SourceDependencyDimension values")
        object.__setattr__(self, "changed_dimensions", dimensions)
        object.__setattr__(self, "reason_codes", _sorted_unique(self.reason_codes, "reason_codes"))
        object.__setattr__(self, "residuals", _dedupe_residuals(list(self.residuals)))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_correction_assessment.internal.v1",
            "correction_event_id": self.correction_event_id,
            "delta_assessment_id": self.delta.assessment_id,
            "status": self.status.value,
            "changed_dimensions": [item.value for item in self.changed_dimensions],
            "recompute_class": self.recompute_class.value,
            "effect_from": self.effect_from,
            "reason_codes": list(self.reason_codes),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }

    @property
    def assessment_id(self) -> str:
        return leaf_hash("source_correction_assessment", self.to_canonical_dict())


CorrectionAssessment = SourceCorrectionAssessment


def _invalid_delta_assessment(
    delta: SourceUnitDeltaAccount,
    residuals: list[SourceHistoryResidual],
) -> DeltaAssessment:
    return DeltaAssessment(
        delta_account_id=delta.delta_account_id,
        relation_status=SourceDeltaStatus.INVALID.value,
        changed_semantic=False,
        residuals=tuple(residuals),
        status=SourceDeltaStatus.INVALID,
        recompute_class=SourceRecomputeClass.BLOCKED,
    )


def assess_source_delta(account: SourceAccount, delta: SourceUnitDeltaAccount) -> DeltaAssessment:
    """Classify a total unit delta into proof-only, reanchor, legal-state, or blocked.

    The classifier consumes typed revision commitments only.  It never scans
    source prose and never emits a replay operation.  Unknown references remain
    invalid residuals so a caller cannot accidentally treat a partial delta as
    an equivalent source population.
    """
    if not isinstance(account, SourceAccount) or not isinstance(delta, SourceUnitDeltaAccount):
        raise TypeError("assess_source_delta requires SourceAccount and SourceUnitDeltaAccount")
    residuals: list[SourceHistoryResidual] = []
    manifestations = account.manifestation_map
    revisions = account.revision_map
    coordinates = account.coordinate_map
    left = manifestations.get(delta.from_manifestation_id)
    right = manifestations.get(delta.to_manifestation_id)
    if left is None or right is None:
        return _invalid_delta_assessment(delta, [_residual(SourceResidualCode.DELTA_ENDPOINT_MISMATCH, delta.delta_account_id, "delta endpoint is not retained")])
    if left.source_record_id != delta.source_record_id or right.source_record_id != delta.source_record_id:
        return _invalid_delta_assessment(delta, [_residual(SourceResidualCode.DELTA_ENDPOINT_MISMATCH, delta.delta_account_id, "delta endpoint crosses source records")])
    dimensions: set[SourceDependencyDimension] = set()
    affected_coordinates: set[str] = set()
    blocked = False
    if left.manifestation_id != right.manifestation_id:
        dimensions.add(SourceDependencyDimension.MANIFESTATION)
    if left.raw_witness_hash != right.raw_witness_hash:
        dimensions.add(SourceDependencyDimension.RAW_BYTES)
    if left.media_type != right.media_type:
        dimensions.add(SourceDependencyDimension.MEDIA_TYPE)
    if left.locator != right.locator:
        dimensions.add(SourceDependencyDimension.LOCATOR)
    for correspondence in delta.correspondences:
        if correspondence.relation is UnitDeltaRelation.UNCLASSIFIED:
            blocked = True
            residuals.append(_residual(SourceResidualCode.UNCLASSIFIED_DELTA, correspondence.correspondence_id, "unclassified correspondence blocks source revalidation"))
        if correspondence.relation in {UnitDeltaRelation.INSERTED, UnitDeltaRelation.DELETED, UnitDeltaRelation.SPLIT, UnitDeltaRelation.MERGED}:
            dimensions.update({SourceDependencyDimension.UNIT_POPULATION, SourceDependencyDimension.SEMANTIC_TEXT, SourceDependencyDimension.STRUCTURE})
        local_revisions: list[SourceUnitRevision] = []
        for revision_id in (*correspondence.old_revision_ids, *correspondence.new_revision_ids):
            revision = revisions.get(revision_id)
            if revision is None:
                residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, revision_id, "delta references unknown revision"))
            else:
                local_revisions.append(revision)
                affected_coordinates.add(revision.coordinate_id)
        if len(correspondence.old_revision_ids) == 1 and len(correspondence.new_revision_ids) == 1:
            old = revisions.get(correspondence.old_revision_ids[0])
            new = revisions.get(correspondence.new_revision_ids[0])
            if old is None or new is None:
                blocked = True
                continue
            if old.coordinate_id != new.coordinate_id:
                blocked = True
                residuals.append(_residual(SourceResidualCode.WRONG_RECORD_REFERENCE, correspondence.correspondence_id, "one-to-one correspondence changes source coordinate"))
                continue
            coordinate = coordinates.get(old.coordinate_id)
            if coordinate is None:
                blocked = True
                residuals.append(_residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, old.coordinate_id, "revision coordinate is not retained"))
                continue
            affected_coordinates.add(coordinate.coordinate_id)
            if old.manifestation_id != new.manifestation_id:
                dimensions.add(SourceDependencyDimension.MANIFESTATION)
            if old.extraction_profile_id != new.extraction_profile_id:
                dimensions.add(SourceDependencyDimension.EXTRACTION_PROFILE)
            if old.source_anchor_hash != new.source_anchor_hash:
                dimensions.add(SourceDependencyDimension.SOURCE_ANCHOR)
            if old.semantic_text_hash != new.semantic_text_hash:
                dimensions.add(SourceDependencyDimension.SEMANTIC_TEXT)
            if old.structure_root != new.structure_root:
                dimensions.add(SourceDependencyDimension.STRUCTURE)
            if old.semantic_metadata_root != new.semantic_metadata_root:
                dimensions.add(SourceDependencyDimension.SEMANTIC_METADATA)
            if correspondence.relation is UnitDeltaRelation.EQUIVALENT and set(dimensions) & _SEMANTIC_DEPENDENCY_DIMENSIONS:
                blocked = True
                residuals.append(_residual(SourceResidualCode.UNCLASSIFIED_DELTA, correspondence.correspondence_id, "equivalent correspondence hides a semantic commitment change"))
    if residuals and any(item.code is SourceResidualCode.UNKNOWN_EVENT_REFERENCE for item in residuals):
        blocked = True
    if blocked:
        status = SourceDeltaStatus.BLOCKED_UNCLASSIFIED
        recompute = SourceRecomputeClass.BLOCKED
    elif dimensions & _SEMANTIC_DEPENDENCY_DIMENSIONS:
        status = SourceDeltaStatus.EXACT
        recompute = SourceRecomputeClass.LEGAL_STATE
    elif dimensions & _REANCHOR_DIMENSIONS:
        status = SourceDeltaStatus.EXACT
        recompute = SourceRecomputeClass.REANCHOR
    elif dimensions:
        status = SourceDeltaStatus.EXACT
        recompute = SourceRecomputeClass.PROOF_ONLY
    else:
        status = SourceDeltaStatus.EXACT
        recompute = SourceRecomputeClass.NONE
    return DeltaAssessment(
        delta_account_id=delta.delta_account_id,
        relation_status=status.value,
        changed_semantic=bool(dimensions & _SEMANTIC_DEPENDENCY_DIMENSIONS),
        residuals=tuple(residuals),
        status=status,
        changed_dimensions=tuple(sorted(dimensions, key=lambda item: item.value)),
        affected_coordinate_ids=tuple(sorted(affected_coordinates)),
        recompute_class=recompute,
    )


assess_delta = assess_source_delta


def assess_source_correction(account: SourceAccount, correction: SourceCorrectionRecord) -> SourceCorrectionAssessment:
    """Assess one correction while retaining its kind/effect boundaries."""
    if not isinstance(account, SourceAccount) or not isinstance(correction, SourceCorrectionRecord):
        raise TypeError("assess_source_correction requires SourceAccount and SourceCorrectionRecord")
    delta = account.delta_map.get(correction.delta_account_id)
    if delta is None:
        residual = _residual(SourceResidualCode.UNKNOWN_EVENT_REFERENCE, correction.correction_event_id, "correction references unknown delta account")
        return SourceCorrectionAssessment(correction.correction_event_id, DeltaAssessment(correction.delta_account_id, SourceDeltaStatus.INVALID.value, False, (residual,), SourceDeltaStatus.INVALID, (), (), SourceRecomputeClass.BLOCKED), SourceDeltaStatus.INVALID, (), SourceRecomputeClass.BLOCKED, residuals=(residual,))
    delta_assessment = assess_source_delta(account, delta)
    residuals = list(delta_assessment.residuals)
    residuals.extend(_correction_record_residuals(correction))
    dimensions = set(delta_assessment.changed_dimensions)
    reasons = {item.code.value for item in residuals}
    status = delta_assessment.status
    recompute = delta_assessment.recompute_class
    effect_from = correction.effect_from
    official = correction.correction_kind in {"official_corrigendum", "official", "corrigendum"}
    if official:
        if correction.legal_effect == LegalEffect.UNRESOLVED.value:
            status = SourceDeltaStatus.BLOCKED_UNCLASSIFIED
            recompute = SourceRecomputeClass.BLOCKED
            reasons.add("official_corrigendum_legal_effect_unresolved")
        elif correction.legal_effect in {LegalEffect.RELATES_BACK.value, LegalEffect.FROM_CORRECTION_DATE.value}:
            dimensions.add(SourceDependencyDimension.LEGAL_EFFECT)
            if recompute is not SourceRecomputeClass.BLOCKED:
                recompute = SourceRecomputeClass.LEGAL_STATE
        elif correction.legal_effect == LegalEffect.EVIDENCE_ONLY.value:
            reasons.add("official_corrigendum_evidence_only")
    if correction.correction_kind in {"keeper_republication", "keeper_correction", "extraction_revision", "extraction_correction"} and any(
        item.code is SourceResidualCode.CORRECTION_LEGAL_EFFECT_FORBIDDEN for item in residuals
    ):
        status = SourceDeltaStatus.BLOCKED_UNCLASSIFIED
        recompute = SourceRecomputeClass.BLOCKED
    if any(item.code in {SourceResidualCode.CORRECTION_INSTRUMENT_MISSING, SourceResidualCode.CORRECTION_REVIEW_MISSING, SourceResidualCode.CORRECTION_ENDPOINT_INVALID, SourceResidualCode.CORRECTION_KIND_INVALID} for item in residuals):
        status = SourceDeltaStatus.BLOCKED_UNCLASSIFIED
        recompute = SourceRecomputeClass.BLOCKED
    return SourceCorrectionAssessment(
        correction_event_id=correction.correction_event_id,
        delta=delta_assessment,
        status=status,
        changed_dimensions=tuple(sorted(dimensions, key=lambda item: item.value)),
        recompute_class=recompute,
        effect_from=effect_from,
        reason_codes=tuple(sorted(reasons)),
        residuals=tuple(residuals),
    )


assess_correction = assess_source_correction


@dataclass(frozen=True, slots=True, match_args=False)
class SourceChange:
    change_id: str
    affected_coordinate_ids: tuple[str, ...]
    changed_dimensions: tuple[SourceDependencyDimension, ...]
    recompute_class: SourceRecomputeClass
    effect_from: str = ""

    def __post_init__(self) -> None:
        _hash(self.change_id, "change_id")
        object.__setattr__(self, "affected_coordinate_ids", _sorted_unique(self.affected_coordinate_ids, "affected_coordinate_ids"))
        dimensions = tuple(sorted(set(self.changed_dimensions), key=lambda item: item.value))
        if any(not isinstance(item, SourceDependencyDimension) for item in dimensions):
            raise TypeError("changed_dimensions must contain SourceDependencyDimension values")
        object.__setattr__(self, "changed_dimensions", dimensions)
        if type(self.effect_from) is not str or self.effect_from != self.effect_from.strip():
            raise ValueError("effect_from must be stripped text")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_change.internal.v1",
            "change_id": self.change_id,
            "affected_coordinate_ids": list(self.affected_coordinate_ids),
            "changed_dimensions": [item.value for item in self.changed_dimensions],
            "recompute_class": self.recompute_class.value,
            "effect_from": self.effect_from,
        }


def source_change_from_delta(delta: DeltaAssessment) -> SourceChange:
    return SourceChange(delta.assessment_id, delta.affected_coordinate_ids, delta.changed_dimensions, delta.recompute_class)


def source_change_from_correction(assessment: SourceCorrectionAssessment) -> SourceChange:
    return SourceChange(assessment.assessment_id, assessment.delta.affected_coordinate_ids, assessment.changed_dimensions, assessment.recompute_class, assessment.effect_from)


@dataclass(frozen=True, slots=True, match_args=False)
class SourceInvalidationEntry:
    artifact_id: str
    action: SourceRebuildAction
    cause: str

    def __post_init__(self) -> None:
        _hash(self.artifact_id, "artifact_id")
        if not isinstance(self.action, SourceRebuildAction):
            raise TypeError("action must be SourceRebuildAction")
        _text(self.cause, "cause")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"artifact_id": self.artifact_id, "action": self.action.value, "cause": self.cause}


InvalidationEntry = SourceInvalidationEntry


@dataclass(frozen=True, slots=True, match_args=False)
class SourceInvalidationPlan:
    change_id: str
    entries: tuple[SourceInvalidationEntry, ...] = ()
    retained_artifact_ids: tuple[str, ...] = ()
    residuals: tuple[SourceHistoryResidual, ...] = ()

    def __post_init__(self) -> None:
        _hash(self.change_id, "change_id")
        object.__setattr__(self, "entries", tuple(sorted(self.entries, key=lambda item: item.artifact_id)))
        object.__setattr__(self, "retained_artifact_ids", _sorted_unique(self.retained_artifact_ids, "retained_artifact_ids"))
        object.__setattr__(self, "residuals", _dedupe_residuals(list(self.residuals)))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.source_invalidation_plan.internal.v1",
            "change_id": self.change_id,
            "entries": [item.to_canonical_dict() for item in self.entries],
            "retained_artifact_ids": list(self.retained_artifact_ids),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
        }

    @property
    def plan_id(self) -> str:
        return leaf_hash("source_invalidation_plan", self.to_canonical_dict())


InvalidationPlan = SourceInvalidationPlan


def _source_interval_intersects(dependency: SourceDependency, effect_from: str) -> bool:
    if not effect_from:
        return True
    if dependency.valid_to_exclusive and dependency.valid_to_exclusive <= effect_from:
        return False
    return not dependency.valid_from or dependency.valid_from < effect_from or dependency.valid_from == effect_from


_STAGE_ACTIONS: dict[SourceArtifactStage, SourceRebuildAction] = {
    SourceArtifactStage.SOURCE_ACCOUNT: SourceRebuildAction.REROOT_PROOF,
    SourceArtifactStage.EXTRACTION: SourceRebuildAction.REEXTRACT,
    SourceArtifactStage.SURFACE: SourceRebuildAction.REPARSE,
    SourceArtifactStage.RESOLUTION: SourceRebuildAction.RERESOLVE,
    SourceArtifactStage.OPERATION: SourceRebuildAction.RECOMPILE,
    SourceArtifactStage.TRANSITION: SourceRebuildAction.REREPLAY,
    SourceArtifactStage.SELECTION: SourceRebuildAction.RESELECT,
    SourceArtifactStage.PROJECTION: SourceRebuildAction.REPROJECT,
    SourceArtifactStage.ATTESTATION_COVERAGE: SourceRebuildAction.RECHECK,
}


def compute_source_invalidation_plan(
    account: SourceAccount,
    artifacts: tuple[SourceDerivedArtifact, ...] | list[SourceDerivedArtifact],
    change: SourceChange,
) -> SourceInvalidationPlan:
    """Compute minimal declared source-to-artifact revalidation closure."""
    del account  # The change is already derived from the typed account seam.
    artifact_rows = tuple(artifacts)
    by_id: dict[str, SourceDerivedArtifact] = {}
    residuals: list[SourceHistoryResidual] = []
    for artifact in artifact_rows:
        if artifact.artifact_id in by_id:
            residuals.append(_residual(SourceResidualCode.DEPENDENCY_UNKNOWN_ARTIFACT, artifact.artifact_id, "duplicate artifact id"))
        by_id[artifact.artifact_id] = artifact
    for artifact in artifact_rows:
        for dependency_id in artifact.artifact_dependencies:
            if dependency_id not in by_id:
                residuals.append(_residual(SourceResidualCode.DEPENDENCY_UNKNOWN_ARTIFACT, artifact.artifact_id, f"artifact dependency {dependency_id} is not retained"))
    adjacency = {artifact.artifact_id: set(artifact.artifact_dependencies) for artifact in artifact_rows}
    visiting: set[str] = set()
    visited: set[str] = set()
    cycle_nodes: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            cycle_nodes.add(node)
            return
        if node in visited:
            return
        visiting.add(node)
        for child in adjacency.get(node, set()):
            visit(child)
        visiting.remove(node)
        visited.add(node)

    for artifact_id in adjacency:
        visit(artifact_id)
    for artifact_id in sorted(cycle_nodes):
        residuals.append(_residual(SourceResidualCode.DEPENDENCY_CYCLE, artifact_id, "derived artifact dependency graph contains a cycle"))

    affected = set(change.affected_coordinate_ids)
    changed = set(change.changed_dimensions)
    invalid: dict[str, SourceInvalidationEntry] = {}
    for artifact in artifact_rows:
        for dependency in artifact.source_dependencies:
            if dependency.coordinate_id not in affected or not (set(dependency.dimensions) & changed) or not _source_interval_intersects(dependency, change.effect_from):
                continue
            if change.recompute_class is SourceRecomputeClass.BLOCKED or artifact.artifact_id in cycle_nodes:
                action = SourceRebuildAction.BLOCKED
            elif set(dependency.dimensions) & changed <= _PROOF_ONLY_DIMENSIONS:
                action = SourceRebuildAction.REROOT_PROOF
            elif set(dependency.dimensions) & changed & _REANCHOR_DIMENSIONS and artifact.stage in {
                SourceArtifactStage.EXTRACTION,
                SourceArtifactStage.SURFACE,
                SourceArtifactStage.RESOLUTION,
                SourceArtifactStage.OPERATION,
            }:
                action = SourceRebuildAction.REANCHOR
            else:
                action = _STAGE_ACTIONS[artifact.stage]
            invalid[artifact.artifact_id] = SourceInvalidationEntry(artifact.artifact_id, action, "direct_source_dependency")
            break
    changed_closure = True
    while changed_closure:
        changed_closure = False
        for artifact in artifact_rows:
            if artifact.artifact_id in invalid:
                continue
            parents = sorted(set(artifact.artifact_dependencies) & set(invalid))
            if not parents:
                continue
            action = SourceRebuildAction.BLOCKED if change.recompute_class is SourceRecomputeClass.BLOCKED or artifact.artifact_id in cycle_nodes else _STAGE_ACTIONS[artifact.stage]
            invalid[artifact.artifact_id] = SourceInvalidationEntry(artifact.artifact_id, action, "transitive:" + ",".join(parents))
            changed_closure = True
    retained = tuple(sorted(set(by_id) - set(invalid)))
    return SourceInvalidationPlan(change.change_id, tuple(invalid.values()), retained, tuple(residuals))


compute_invalidation_plan = compute_source_invalidation_plan


@dataclass(frozen=True, slots=True, match_args=False)
class SourceHistoryProductionAdapter:
    """Read-only production crosswalk of existing source-history owners.

    This carrier deliberately composes the existing policy, selection,
    historical-bundle, currentness, and invalidation owners.  It does not
    introduce a second source ontology or turn a source result into replay
    authority.  A missing optional current selection is retained as
    ``currentness=None``; no currentness is inferred from a source label or a
    presumed account head.
    """

    policy: SourceHistoryPolicy
    selection: SourceSelectionResult
    historical_bundle: SourceHistoryBundle | None = None
    historical_check: SourceBundleCheckResult | None = None
    current_policy: SourceHistoryPolicy | None = None
    current_selection: SourceSelectionResult | None = None
    currentness: SourceCurrentnessResult | None = None
    changes: tuple[SourceChange, ...] = ()
    invalidation_plans: tuple[SourceInvalidationPlan, ...] = ()
    acquisition_crosswalk: SourceAcquisitionCrosswalk | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.policy) is not SourceHistoryPolicy:
            raise SourceHistoryProductionAdapterError(
                "policy must be exactly SourceHistoryPolicy"
            )
        if type(self.selection) is not SourceSelectionResult:
            raise SourceHistoryProductionAdapterError(
                "selection must be exactly SourceSelectionResult"
            )
        if self.selection.policy_root != self.policy.policy_root:
            raise SourceHistoryProductionAdapterError(
                "selection policy root does not match policy"
            )
        if self.historical_bundle is None:
            if self.historical_check is not None:
                raise SourceHistoryProductionAdapterError(
                    "historical_check requires historical_bundle"
                )
        elif type(self.historical_bundle) is not SourceHistoryBundle:
            raise SourceHistoryProductionAdapterError(
                "historical_bundle must be exactly SourceHistoryBundle or None"
            )
        if self.historical_check is not None and type(self.historical_check) is not SourceBundleCheckResult:
            raise SourceHistoryProductionAdapterError(
                "historical_check must be exactly SourceBundleCheckResult or None"
            )
        if self.historical_check is not None:
            bundle = self.historical_bundle
            if bundle is None:
                raise AssertionError("invariant violated: bundle is not None")
            if self.historical_check.bundle_id != bundle.bundle_id:
                raise SourceHistoryProductionAdapterError(
                    "historical_check does not belong to historical_bundle"
                )
        if self.historical_bundle is not None:
            # A caller-supplied selection can carry the same source-account
            # head while presenting a stale or foreign membership projection.
            # Head validation alone cannot bind that projection to the
            # historical bundle being checked. Keep the source context exact
            # at this waist; do not let a lookalike selection become the
            # adapter's historical context.
            bundle = self.historical_bundle
            if (
                self.selection.source_account_head != bundle.source_account_head
                or self.selection.manifestations != bundle.manifestations
                or self.selection.revisions != bundle.revisions
                or self.selection.correction_event_ids
                != bundle.correction_event_ids
            ):
                raise SourceHistoryProductionAdapterError(
                    "selection does not bind the exact historical bundle source context"
                )
        if self.current_selection is None:
            if self.current_policy is not None or self.currentness is not None:
                raise SourceHistoryProductionAdapterError(
                    "current policy/currentness requires current_selection"
                )
        else:
            if type(self.current_selection) is not SourceSelectionResult:
                raise SourceHistoryProductionAdapterError(
                    "current_selection must be exactly SourceSelectionResult or None"
                )
            if self.current_policy is None or type(self.current_policy) is not SourceHistoryPolicy:
                raise SourceHistoryProductionAdapterError(
                    "current_selection requires current_policy"
                )
            if self.current_selection.policy_root != self.current_policy.policy_root:
                raise SourceHistoryProductionAdapterError(
                    "current selection policy root does not match current policy"
                )
            if type(self.currentness) is not SourceCurrentnessResult:
                raise SourceHistoryProductionAdapterError(
                    "current_selection requires a typed currentness result"
                )
            historical_id = (
                self.historical_bundle.bundle_id
                if self.historical_bundle is not None
                else self.selection.selection_id
            )
            if self.currentness.historical_selection_id != historical_id:
                raise SourceHistoryProductionAdapterError(
                    "currentness historical id does not match selected history"
                )
            if self.currentness.current_selection_id != self.current_selection.selection_id:
                raise SourceHistoryProductionAdapterError(
                    "currentness current id does not match current selection"
                )
        changes = tuple(sorted(self.changes, key=lambda item: item.change_id))
        if any(type(item) is not SourceChange for item in changes):
            raise SourceHistoryProductionAdapterError(
                "changes must contain exactly SourceChange values"
            )
        if len({item.change_id for item in changes}) != len(changes):
            raise SourceHistoryProductionAdapterError(
                "changes contain duplicate change ids"
            )
        plans = tuple(sorted(self.invalidation_plans, key=lambda item: item.change_id))
        if any(type(item) is not SourceInvalidationPlan for item in plans):
            raise SourceHistoryProductionAdapterError(
                "invalidation_plans must contain exactly SourceInvalidationPlan values"
            )
        if len({item.change_id for item in plans}) != len(plans):
            raise SourceHistoryProductionAdapterError(
                "invalidation_plans contain duplicate change ids"
            )
        if tuple(item.change_id for item in plans) != tuple(item.change_id for item in changes):
            raise SourceHistoryProductionAdapterError(
                "invalidation plans must cover exactly the supplied changes"
            )
        if self.acquisition_crosswalk is not None and type(self.acquisition_crosswalk) is not SourceAcquisitionCrosswalk:
            raise SourceHistoryProductionAdapterError(
                "acquisition_crosswalk must be exactly SourceAcquisitionCrosswalk or None"
            )
        object.__setattr__(self, "changes", changes)
        object.__setattr__(self, "invalidation_plans", plans)

    @property
    def policy_root(self) -> str:
        return self.policy.policy_root

    @property
    def source_account_head(self) -> SourceAccountHead:
        """Exact head supplied by the historical selection owner."""

        return self.selection.source_account_head

    @property
    def account_head(self) -> int:
        return self.selection.account_head

    @property
    def availability(self) -> SourceAvailabilityStatus:
        return self.selection.availability

    @property
    def historical(self) -> SourceHistoricalStatus:
        return self.selection.historical

    @property
    def current_source_account_head(self) -> SourceAccountHead | None:
        return (
            self.current_selection.source_account_head
            if self.current_selection is not None
            else None
        )

    @property
    def current_account_head(self) -> int | None:
        return (
            self.current_selection.account_head
            if self.current_selection is not None
            else None
        )

    @property
    def current_availability(self) -> SourceAvailabilityStatus | None:
        return self.current_selection.availability if self.current_selection is not None else None

    @property
    def current_historical(self) -> SourceHistoricalStatus | None:
        return self.current_selection.historical if self.current_selection is not None else None

    @property
    def adapter_id(self) -> str:
        return leaf_hash("source_history_production_adapter", self.to_canonical_dict(include_id=False))

    def to_canonical_dict(self, *, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.source_history_production_adapter.internal.v1",
            "policy": self.policy.to_canonical_dict(),
            "selection": self.selection.to_canonical_dict(),
            "historical_bundle": (
                self.historical_bundle.to_canonical_dict()
                if self.historical_bundle is not None
                else None
            ),
            "historical_check": (
                self.historical_check.to_canonical_dict()
                if self.historical_check is not None
                else None
            ),
            "current_policy": (
                self.current_policy.to_canonical_dict()
                if self.current_policy is not None
                else None
            ),
            "current_selection": (
                self.current_selection.to_canonical_dict()
                if self.current_selection is not None
                else None
            ),
            "currentness": (
                {
                    "status": self.currentness.status.value,
                    "historical_selection_id": self.currentness.historical_selection_id,
                    "current_selection_id": self.currentness.current_selection_id,
                    "reason_codes": [item.value for item in self.currentness.reason_codes],
                }
                if self.currentness is not None
                else None
            ),
            "changes": [item.to_canonical_dict() for item in self.changes],
            "invalidation_plans": [item.to_canonical_dict() for item in self.invalidation_plans],
            "acquisition_crosswalk": (
                self.acquisition_crosswalk.to_canonical_dict()
                if self.acquisition_crosswalk is not None
                else None
            ),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }
        if include_id:
            body["adapter_id"] = self.adapter_id
        return body


def build_source_history_production_adapter(
    account: SourceAccount,
    policy: SourceHistoryPolicy,
    *,
    selection: SourceSelectionResult | None = None,
    account_head: int | None = None,
    historical_bundle: SourceHistoryBundle | None = None,
    current_account: SourceAccount | None = None,
    current_policy: SourceHistoryPolicy | None = None,
    current_head: int | None = None,
    current_selection: SourceSelectionResult | None = None,
    artifacts: tuple[SourceDerivedArtifact, ...] | list[SourceDerivedArtifact] = (),
    changes: tuple[SourceChange, ...] | list[SourceChange] = (),
    acquisition_crosswalk: SourceAcquisitionCrosswalk | None = None,
) -> SourceHistoryProductionAdapter:
    """Build a source-only production view from existing typed owner facts.

    Account heads and currentness come only from ``SourceAccount`` selection
    and the existing comparison functions.  A caller may supply an exact
    selection/current selection when those were already produced by a
    frontend; otherwise this helper invokes :func:`select_sources` with the
    explicit account/head inputs.  It never accepts a label as a head.
    """

    if type(account) is not SourceAccount:
        raise SourceHistoryProductionAdapterError(
            "account must be exactly SourceAccount"
        )
    if type(policy) is not SourceHistoryPolicy:
        raise SourceHistoryProductionAdapterError(
            "policy must be exactly SourceHistoryPolicy"
        )
    if acquisition_crosswalk is not None:
        if type(acquisition_crosswalk) is not SourceAcquisitionCrosswalk:
            raise SourceHistoryProductionAdapterError(
                "acquisition_crosswalk must be exactly SourceAcquisitionCrosswalk or None"
            )
        retained_record = account.record_map.get(acquisition_crosswalk.source_record_id)
        retained_manifestation = account.manifestation_map.get(
            acquisition_crosswalk.manifestation_id
        )
        if retained_record is None:
            raise SourceHistoryProductionAdapterError(
                "acquisition crosswalk source record is not retained by account"
            )
        if retained_manifestation is None:
            raise SourceHistoryProductionAdapterError(
                "acquisition crosswalk manifestation is not retained by account"
            )
        if retained_manifestation.source_record_id != retained_record.source_record_id:
            raise SourceHistoryProductionAdapterError(
                "acquisition crosswalk manifestation does not close over source record"
            )

    def _check_selection_head(
        candidate_account: SourceAccount,
        candidate_selection: SourceSelectionResult,
        *,
        label: str,
    ) -> None:
        if not verify_source_account_head(
            candidate_account,
            candidate_selection.source_account_head,
            up_to=candidate_selection.account_head,
        ):
            raise SourceHistoryProductionAdapterError(
                f"{label} source-account head does not match account"
            )
        # When the selection claims the account's live ledger head, an
        # unreferenced extra population row is not an ignorable future row:
        # there is no later sequence at which it could belong.  Compare the
        # full account head as well so a selection from another account cannot
        # be smuggled through a prefix-only projection.
        live_head = candidate_account.account_head
        if (
            candidate_selection.account_head == live_head.source_ledger_head
            and candidate_selection.source_account_head != live_head
        ):
            raise SourceHistoryProductionAdapterError(
                f"{label} source-account head does not match live account"
            )

    if selection is None:
        selected = select_sources(
            account,
            policy,
            account_head=(historical_bundle.account_head if historical_bundle is not None else account_head),
        )
    else:
        if type(selection) is not SourceSelectionResult:
            raise SourceHistoryProductionAdapterError(
                "selection must be exactly SourceSelectionResult or None"
            )
        _check_selection_head(account, selection, label="selection")
        selected = selection
    historical_check = (
        check_bundle(
            account,
            historical_bundle,
            policy,
            account_head=historical_bundle.account_head,
        )
        if historical_bundle is not None
        else None
    )
    if current_policy is None and (current_account is not None or current_selection is not None):
        current_policy = policy
    if current_selection is None and current_account is not None:
        current_selection = select_sources(
            current_account,
            current_policy if current_policy is not None else policy,
            account_head=current_head,
        )
    if (
        historical_bundle is not None
        and current_selection is not None
        and current_account is None
    ):
        raise SourceHistoryProductionAdapterError(
            "historical-bundle currentness requires current SourceAccount"
        )
    if current_selection is not None and current_account is not None:
        _check_selection_head(current_account, current_selection, label="current selection")
    elif current_selection is not None:
        # A current selection is a claim about a particular source-account
        # head.  Without the account that owns that head there is no
        # independent binding to check: ``compare_source_currentness`` would
        # otherwise accept a foreign, caller-supplied selection based only on
        # membership/policy fields.  Reject the unbound lane rather than
        # silently treating the selection's own head as its authority.
        raise SourceHistoryProductionAdapterError(
            "current selection requires current SourceAccount for head binding"
        )
    currentness: SourceCurrentnessResult | None = None
    if current_selection is not None:
        if historical_bundle is not None and current_account is not None:
            currentness = compare_bundle_currentness(
                current_account,
                historical_bundle,
                current_policy if current_policy is not None else policy,
                account_head=current_head,
            )
        else:
            currentness = compare_source_currentness(selected, current_selection)
    artifact_rows = tuple(artifacts)
    change_rows = tuple(changes)
    if any(type(item) is not SourceDerivedArtifact for item in artifact_rows):
        raise SourceHistoryProductionAdapterError(
            "artifacts must contain exactly SourceDerivedArtifact values"
        )
    if any(type(item) is not SourceChange for item in change_rows):
        raise SourceHistoryProductionAdapterError(
            "changes must contain exactly SourceChange values"
        )
    plans = tuple(
        compute_source_invalidation_plan(account, artifact_rows, change)
        for change in change_rows
    )
    return SourceHistoryProductionAdapter(
        policy=policy,
        selection=selected,
        historical_bundle=historical_bundle,
        historical_check=historical_check,
        current_policy=current_policy,
        current_selection=current_selection,
        currentness=currentness,
        changes=change_rows,
        invalidation_plans=plans,
        acquisition_crosswalk=acquisition_crosswalk,
    )


def build_source_history_production_adapter_from_acquisition(
    account: SourceAccount,
    policy: SourceHistoryPolicy,
    *,
    source_record: SourceRecord,
    acquisition_manifestation: AcquisitionSourceManifestation,
    substrate_manifestation: SourceManifestation,
    selection: SourceSelectionResult | None = None,
    account_head: int | None = None,
    historical_bundle: SourceHistoryBundle | None = None,
    current_account: SourceAccount | None = None,
    current_policy: SourceHistoryPolicy | None = None,
    current_head: int | None = None,
    current_selection: SourceSelectionResult | None = None,
    artifacts: tuple[SourceDerivedArtifact, ...] | list[SourceDerivedArtifact] = (),
    changes: tuple[SourceChange, ...] | list[SourceChange] = (),
) -> SourceHistoryProductionAdapter:
    """Build the production adapter after admitting an exact acquisition crosswalk.

    ``acquisition_manifestation`` is intentionally accepted at this seam as a
    typed core carrier at runtime; the crosswalk checker rejects lookalikes and
    retains a typed input residual rather than deriving identity from a locator
    label.  The helper does not infer source authenticity/currentness or replay
    authority from the successful binding.
    """

    crosswalk = build_source_acquisition_crosswalk(
        source_record,
        acquisition_manifestation,
        substrate_manifestation,
    )
    return build_source_history_production_adapter(
        account,
        policy,
        selection=selection,
        account_head=account_head,
        historical_bundle=historical_bundle,
        current_account=current_account,
        current_policy=current_policy,
        current_head=current_head,
        current_selection=current_selection,
        artifacts=artifacts,
        changes=changes,
        acquisition_crosswalk=crosswalk,
    )


__all__ = [
    "ArtifactStage",
    "AvailabilityEvent",
    "BundleCheckStatus",
    "CorrespondenceKind",
    "CorrectionAssessment",
    "DeltaAssessment",
    "DeltaStatus",
    "DependencyDimension",
    "DerivedArtifact",
    "DesignationAction",
    "EventEnvelope",
    "InvalidationEntry",
    "InvalidationPlan",
    "ManifestationDesignationEvent",
    "ManifestationObservationEvent",
    "PinnedSelection",
    "PolicyMode",
    "RebuildAction",
    "RecomputeClass",
    "RevisionMembership",
    "SelectionStatus",
    "SourceAccount",
    "SourceAccountHead",
    "SourceAcquisitionCrosswalk",
    "SourceAvailabilityStatus",
    "SourceArtifactStage",
    "SourceBundle",
    "SourceBundleCheckResult",
    "SourceBundleCheckStatus",
    "SourceChange",
    "SourceCoordinateCrosswalk",
    "SourceCoordinateCrosswalkDisposition",
    "SourceCorrectionAssessment",
    "SourceCorrectionClosure",
    "SourceCorrectionEvent",
    "SourceCorrectionRecord",
    "SourceCurrentnessResult",
    "SourceCurrentnessStatus",
    "SourceDerivedArtifact",
    "SourceDependency",
    "SourceDependencyDimension",
    "SourceEventKind",
    "SourceHistoryError",
    "SourceHistoryProductionAdapter",
    "SourceHistoryProductionAdapterError",
    "SourceHistoryBundle",
    "SourceHistoryAccount",
    "SourceHistoricalStatus",
    "SourceHistoryPolicy",
    "SourceHistoryResidual",
    "SourceMembership",
    "SourcePolicyMode",
    "SourcePolicyProfile",
    "SourceRebuildAction",
    "SourceRecomputeClass",
    "SourceResidualCode",
    "SourceSelectionResult",
    "SourceSelectionStatus",
    "SourceTransitionWitness",
    "HistoricalStatus",
    "SourceUnitCoordinate",
    "SourceUnitDeltaAccount",
    "SourceUnitRevision",
    "SourceWorkBindingAssessment",
    "SourceWorkBindingVerdict",
    "SourceDeltaError",
    "SourceHistoryAccount",
    "UnitCorrespondence",
    "UnitDelta",
    "UnitDeltaAccount",
    "UnitDeltaRelation",
    "UnitDesignationEvent",
    "UnitRevisionDesignationEvent",
    "assess_correction",
    "assess_delta",
    "assess_source_correction",
    "assess_source_delta",
    "check_bundle",
    "check_source_correction_closure",
    "compare_source_currentness",
    "compare_bundle_currentness",
    "compare_source_bundle_currentness",
    "compute_invalidation_plan",
    "compute_source_invalidation_plan",
    "build_source_history_production_adapter",
    "build_source_history_production_adapter_from_acquisition",
    "check_source_history_account",
    "check_unit_delta_account",
    "derive_event_envelope_id",
    "derive_source_account_head",
    "derive_source_history_root",
    "freeze_bundle",
    "source_change_from_correction",
    "source_change_from_delta",
    "select_source_policy",
    "select_sources",
    "verify_source_account_head",
]
