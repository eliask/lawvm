"""Frozen carriers for independent predecessor capture evidence.

JSON is a local projection only. Unavailable products are explicit failure
variants, never empty successful trees or guessed values.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from lawvm.substrate.canonical_json import JsonValue


class CapturePhaseDisposition(StrEnum):
    """Closed disposition for one requested capture phase."""

    COMPLETE = "complete_capture"
    FAILED = "failed"
    MISSING = "missing"
    MISMATCHED = "mismatched"
    UNSUPPORTED = "unsupported"
    NOT_INVOKED_BY_PROFILE = "not_invoked_by_profile"


class CaptureOverallDisposition(StrEnum):
    COMPLETE = "complete_capture"
    FAILED = "failed"
    MISMATCHED = "mismatched"
    MISSING = "missing"


class SourceBasisKind(StrEnum):
    SUPPLIED_EXACT_SOURCE = "supplied_exact_source"
    MAINTAINED_SELECTED_SOURCE = "maintained_selected_source"


class AssessedSourceHorizon(StrEnum):
    UNRESOLVED = "source_horizon_unresolved"
    ORIGINAL_ENACTMENT = "original_enactment_source_horizon"
    IMPORTED_SNAPSHOT = "imported_snapshot_source_horizon"


class HorizonEvidenceKind(StrEnum):
    REQUEST_DEFAULT_ONLY = "request_default_only"
    ARCHIVE_ROUTE_OBSERVATION = "archive_route_observation"
    DIGEST_READ_BINDING_ONLY = "digest_read_binding_only"
    REVIEWED_SOURCE_REGIME_HORIZON = "reviewed_source_regime_horizon"
    EXISTING_CHECKED_SOURCE_HORIZON = "existing_checked_source_horizon"
    CONFLICTING_OR_MISSING = "conflicting_or_missing_horizon_evidence"


class SeedDateState(StrEnum):
    """Static profile does not compute timeline seed dates."""

    NOT_COMPUTED_BY_PROFILE = "not_computed_by_profile"


class SeedProductKind(StrEnum):
    STATIC_POPULATION = "static_population"
    UNAVAILABLE = "unavailable"


class CorrespondenceStatus(StrEnum):
    EXACT_ANCHOR = "exact_anchor"
    UNRESOLVED_MAPPING = "unresolved_mapping"
    OUTSIDE_SCOPE = "outside_scope"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True, slots=True)
class CapturePhaseResult:
    phase: str
    disposition: CapturePhaseDisposition
    detail: str = ""
    diagnostic_snippet: str = ""


@dataclass(frozen=True, slots=True)
class RetainedByteCustody:
    """Content-bound archive/member custody for retained source bytes."""

    archive_path: str
    member_locator: str
    member_content_digest: str
    archive_entry_name: str | None
    retained_byte_digest: str


@dataclass(frozen=True, slots=True)
class SourceUseBinding:
    """One source-use reference bound to retained bytes (not a selector)."""

    use_kind: Literal["metadata", "body_structure", "body_text"]
    content_digest: str
    locator: str | None
    binding_note: str


@dataclass(frozen=True, slots=True)
class UpstreamSourceReadProjection:
    """Checked projection of the upstream ``SourceReadResult`` account.

    Conserves producer/claim/account evidence without granting replay authority.
    ``kind="retained"`` means a staged ``SourceReadResult`` was returned
    (including an unavailable *terminal value* that still carries its account).
    ``kind="unavailable"`` means no staged result was obtained at all; it must
    not erase a returned account or invent an empty successful one.
    """

    kind: Literal["retained", "unavailable"]
    producer_id: str | None
    producer_revision: str | None
    claim: dict[str, JsonValue] | None
    terminal_disposition: str | None
    evidence_witnesses: tuple[dict[str, JsonValue], ...]
    residuals: tuple[dict[str, JsonValue], ...]
    findings: tuple[dict[str, JsonValue], ...]
    coverage: dict[str, JsonValue] | None
    authority_source_admission: dict[str, JsonValue] | None
    produced_content_digest: str | None
    unavailable_reason: str = ""


@dataclass(frozen=True, slots=True)
class FrozenInputManifest:
    purpose: str
    work_id: str
    expected_content_digest: str
    expression_language: str
    expression_role_premise: str
    revision_alias: str
    precommit_record_reference: str
    precommit_digest: str
    digest_provenance: Literal[
        "int_p_review_precommit",
        "supplied_exact_source_premise",
    ]
    transparent_cache_only: bool
    corpus_readonly: bool


@dataclass(frozen=True, slots=True)
class SourceBasisRecord:
    basis_kind: SourceBasisKind
    work_id: str
    claimed_revision_id: str
    revision_label_origin: str
    expected_content_digest: str
    observed_content_digest: str | None
    read_owner: str
    read_disposition: str
    provider_profile_id: str | None
    source_role_observed: str | None
    locator: str | None
    source_lane: str | None
    bytes_retained: bool
    retained_byte_custody: RetainedByteCustody | None
    source_use_bindings: tuple[SourceUseBinding, ...]
    missing_selection_obligations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HorizonAssessment:
    original_request_horizon: str
    assessed_label: AssessedSourceHorizon
    evidence_kind: HorizonEvidenceKind
    evidence_refs: tuple[str, ...]
    subject_scope: str
    assessor_rule: str
    unresolved_or_contradicted_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class InvocationRecord:
    corpus_store_entrypoint: str
    read_entrypoint: str
    from_xml_entrypoint: str
    ir_projection_entrypoint: str
    ir_statute_entrypoint: str
    seed_rows_entrypoint: str
    seed_nodes_entrypoint: str
    seed_identity_entrypoint: str
    normalization_profile: str
    label_postprocessor: str
    seed_label_normalization: str
    ir_statute_id: str
    ir_statute_title: str
    supplements: tuple[()]
    metadata: dict[str, JsonValue]
    declared_exclusions: tuple[str, ...]
    not_invoked_stages: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OldBaseProduct:
    kind: Literal["captured", "unavailable"]
    payload: dict[str, JsonValue] | None
    payload_digest: str | None
    irnode_content_hash: str | None
    statute_context_id: str | None
    title: str | None
    issue_date_observation: str | None
    work_id_requested: str
    work_identity_discrepancy: bool
    normalization_facts: tuple[dict[str, JsonValue], ...]
    ingest_observations: tuple[dict[str, JsonValue], ...]
    ingest_coverage: dict[str, JsonValue] | None
    base_observations: tuple[dict[str, JsonValue], ...]
    source_input_digest: str | None
    unavailable_reason: str = ""


@dataclass(frozen=True, slots=True)
class OldSeedProduct:
    kind: SeedProductKind
    rows: tuple[JsonValue, ...]
    row_identity_roots: tuple[str, ...]
    vector_digest: str | None
    row_count: int
    linked_ir_statute_id: str | None
    linked_base_payload_digest: str | None
    timeline_account: SeedDateState
    effective_seed_date: SeedDateState
    enacted_seed_date: SeedDateState
    seed_status: SeedDateState
    unavailable_reason: str = ""


@dataclass(frozen=True, slots=True)
class SourceToOldAnchor:
    seed_row_index: int
    address_projection: JsonValue
    content_root: str
    identity_root: str
    node_kind: str | None
    node_label: str | None
    source_eid: str | None
    anchor_status: CorrespondenceStatus
    detail: str = ""


@dataclass(frozen=True, slots=True)
class CorrespondenceRecord:
    scope: str
    anchors: tuple[SourceToOldAnchor, ...]
    unmatched_source_notes: tuple[str, ...]
    old_only_or_outside_scope_notes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CaptureAccounting:
    requested_work_id: str
    capture_profile: str
    overall_disposition: CaptureOverallDisposition
    phase_results: tuple[CapturePhaseResult, ...]


@dataclass(frozen=True, slots=True)
class IndependentPredecessorCapture:
    """Internal evidence envelope for one work under one capture profile."""

    schema: str
    capture_profile: str
    capture_profile_version: str
    code_commit: str
    dependency_lockfile_identity: str
    work_id: str
    expression_language: str
    capture_request_identity: str
    execution_receipt: dict[str, JsonValue]
    emission: str
    serving: bool
    replay_authorized: bool
    checked_origin: str
    four_a: str
    frozen_input_manifest: FrozenInputManifest
    source_basis: SourceBasisRecord
    upstream_source_read: UpstreamSourceReadProjection
    horizon_assessment: HorizonAssessment
    invocation: InvocationRecord
    old_base_product: OldBaseProduct
    old_seed_product: OldSeedProduct
    correspondence: CorrespondenceRecord
    accounting: CaptureAccounting
    artifact_digest: str
