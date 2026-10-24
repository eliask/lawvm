"""Canonical JSON projection and domain-separated digests for captures.

Wire decoding is closed: unknown fields at each evidence-record shape fail
before hashing/validation rather than silently dropping evidence.
"""

import hashlib
from collections.abc import Mapping, Sequence
from typing import Literal, cast

from lawvm.finland.independent_predecessor_capture.carriers import (
    AssessedSourceHorizon,
    CaptureAccounting,
    CaptureOverallDisposition,
    CapturePhaseDisposition,
    CapturePhaseResult,
    CorrespondenceRecord,
    CorrespondenceStatus,
    FrozenInputManifest,
    HorizonAssessment,
    HorizonEvidenceKind,
    IndependentPredecessorCapture,
    InvocationRecord,
    OldBaseProduct,
    OldSeedProduct,
    RetainedByteCustody,
    SeedDateState,
    SeedProductKind,
    SourceBasisKind,
    SourceBasisRecord,
    SourceToOldAnchor,
    SourceUseBinding,
    UpstreamSourceReadProjection,
)
from lawvm.finland.independent_predecessor_capture.constants import (
    DOMAIN_ARTIFACT,
    DOMAIN_BASE_PAYLOAD,
    DOMAIN_ENVELOPE,
    DOMAIN_SEED_VECTOR,
    SCHEMA_ID,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash, seq_root


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def base_payload_digest(payload: Mapping[str, JsonValue]) -> str:
    return leaf_hash(DOMAIN_BASE_PAYLOAD, dict(payload))


def seed_vector_digest(rows: Sequence[JsonValue]) -> str:
    row_roots = tuple(
        leaf_hash(
            "fi.independent_predecessor_capture.seed_row",
            row,
        )
        for row in rows
    )
    return seq_root(DOMAIN_SEED_VECTOR, row_roots)


def _reject_unknown_keys(
    data: Mapping[str, JsonValue],
    allowed: frozenset[str],
    path: str,
) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ValueError(f"{path}: unknown fields {unknown}")


_PHASE_KEYS = frozenset(
    {"phase", "disposition", "detail", "diagnostic_snippet"}
)
_MANIFEST_KEYS = frozenset(
    {
        "purpose",
        "work_id",
        "expected_content_digest",
        "expression_language",
        "expression_role_premise",
        "revision_alias",
        "precommit_record_reference",
        "precommit_digest",
        "digest_provenance",
        "transparent_cache_only",
        "corpus_readonly",
    }
)
_CUSTODY_KEYS = frozenset(
    {
        "archive_path",
        "member_locator",
        "member_content_digest",
        "archive_entry_name",
        "retained_byte_digest",
    }
)
_SOURCE_USE_KEYS = frozenset(
    {
        "use_kind",
        "content_digest",
        "locator",
        "binding_note",
    }
)
_BASIS_KEYS = frozenset(
    {
        "basis_kind",
        "work_id",
        "claimed_revision_id",
        "revision_label_origin",
        "expected_content_digest",
        "observed_content_digest",
        "read_owner",
        "read_disposition",
        "provider_profile_id",
        "source_role_observed",
        "locator",
        "source_lane",
        "bytes_retained",
        "retained_byte_custody",
        "source_use_bindings",
        "missing_selection_obligations",
    }
)
_UPSTREAM_KEYS = frozenset(
    {
        "kind",
        "producer_id",
        "producer_revision",
        "claim",
        "terminal_disposition",
        "evidence_witnesses",
        "residuals",
        "findings",
        "coverage",
        "authority_source_admission",
        "produced_content_digest",
        "unavailable_reason",
    }
)
_HORIZON_KEYS = frozenset(
    {
        "original_request_horizon",
        "assessed_label",
        "evidence_kind",
        "evidence_refs",
        "subject_scope",
        "assessor_rule",
        "unresolved_or_contradicted_reasons",
    }
)
_INVOCATION_KEYS = frozenset(
    {
        "corpus_store_entrypoint",
        "read_entrypoint",
        "from_xml_entrypoint",
        "ir_projection_entrypoint",
        "ir_statute_entrypoint",
        "seed_rows_entrypoint",
        "seed_nodes_entrypoint",
        "seed_identity_entrypoint",
        "normalization_profile",
        "label_postprocessor",
        "seed_label_normalization",
        "ir_statute_id",
        "ir_statute_title",
        "supplements",
        "metadata",
        "declared_exclusions",
        "not_invoked_stages",
    }
)
_BASE_KEYS = frozenset(
    {
        "kind",
        "payload",
        "payload_digest",
        "irnode_content_hash",
        "statute_context_id",
        "title",
        "issue_date_observation",
        "work_id_requested",
        "work_identity_discrepancy",
        "normalization_facts",
        "ingest_observations",
        "ingest_coverage",
        "base_observations",
        "source_input_digest",
        "unavailable_reason",
    }
)
_SEED_KEYS = frozenset(
    {
        "kind",
        "rows",
        "row_identity_roots",
        "vector_digest",
        "row_count",
        "linked_ir_statute_id",
        "linked_base_payload_digest",
        "timeline_account",
        "effective_seed_date",
        "enacted_seed_date",
        "seed_status",
        "unavailable_reason",
    }
)
_ANCHOR_KEYS = frozenset(
    {
        "seed_row_index",
        "address_projection",
        "content_root",
        "identity_root",
        "node_kind",
        "node_label",
        "source_eid",
        "anchor_status",
        "detail",
    }
)
_CORR_KEYS = frozenset(
    {
        "scope",
        "anchors",
        "unmatched_source_notes",
        "old_only_or_outside_scope_notes",
    }
)
_ACCT_KEYS = frozenset(
    {
        "requested_work_id",
        "capture_profile",
        "overall_disposition",
        "phase_results",
    }
)
_ENVELOPE_KEYS = frozenset(
    {
        "schema",
        "capture_profile",
        "capture_profile_version",
        "code_commit",
        "dependency_lockfile_identity",
        "work_id",
        "expression_language",
        "capture_request_identity",
        "execution_receipt",
        "emission",
        "serving",
        "replay_authorized",
        "checked_origin",
        "four_a",
        "frozen_input_manifest",
        "source_basis",
        "upstream_source_read",
        "horizon_assessment",
        "invocation",
        "old_base_product",
        "old_seed_product",
        "correspondence",
        "accounting",
        "artifact_digest",
    }
)


def _phase_to_json(phase: CapturePhaseResult) -> dict[str, JsonValue]:
    return {
        "phase": phase.phase,
        "disposition": str(phase.disposition),
        "detail": phase.detail,
        "diagnostic_snippet": phase.diagnostic_snippet,
    }


def _manifest_to_json(manifest: FrozenInputManifest) -> dict[str, JsonValue]:
    return {
        "purpose": manifest.purpose,
        "work_id": manifest.work_id,
        "expected_content_digest": manifest.expected_content_digest,
        "expression_language": manifest.expression_language,
        "expression_role_premise": manifest.expression_role_premise,
        "revision_alias": manifest.revision_alias,
        "precommit_record_reference": manifest.precommit_record_reference,
        "precommit_digest": manifest.precommit_digest,
        "digest_provenance": manifest.digest_provenance,
        "transparent_cache_only": manifest.transparent_cache_only,
        "corpus_readonly": manifest.corpus_readonly,
    }


def _custody_to_json(custody: RetainedByteCustody) -> dict[str, JsonValue]:
    return {
        "archive_path": custody.archive_path,
        "member_locator": custody.member_locator,
        "member_content_digest": custody.member_content_digest,
        "archive_entry_name": custody.archive_entry_name,
        "retained_byte_digest": custody.retained_byte_digest,
    }


def _source_use_to_json(binding: SourceUseBinding) -> dict[str, JsonValue]:
    return {
        "use_kind": binding.use_kind,
        "content_digest": binding.content_digest,
        "locator": binding.locator,
        "binding_note": binding.binding_note,
    }


def _source_basis_to_json(basis: SourceBasisRecord) -> dict[str, JsonValue]:
    custody: JsonValue
    if basis.retained_byte_custody is None:
        custody = None
    else:
        custody = _custody_to_json(basis.retained_byte_custody)
    return {
        "basis_kind": str(basis.basis_kind),
        "work_id": basis.work_id,
        "claimed_revision_id": basis.claimed_revision_id,
        "revision_label_origin": basis.revision_label_origin,
        "expected_content_digest": basis.expected_content_digest,
        "observed_content_digest": basis.observed_content_digest,
        "read_owner": basis.read_owner,
        "read_disposition": basis.read_disposition,
        "provider_profile_id": basis.provider_profile_id,
        "source_role_observed": basis.source_role_observed,
        "locator": basis.locator,
        "source_lane": basis.source_lane,
        "bytes_retained": basis.bytes_retained,
        "retained_byte_custody": custody,
        "source_use_bindings": [
            _source_use_to_json(item) for item in basis.source_use_bindings
        ],
        "missing_selection_obligations": list(basis.missing_selection_obligations),
    }


def _upstream_to_json(
    upstream: UpstreamSourceReadProjection,
) -> dict[str, JsonValue]:
    return {
        "kind": upstream.kind,
        "producer_id": upstream.producer_id,
        "producer_revision": upstream.producer_revision,
        "claim": upstream.claim,
        "terminal_disposition": upstream.terminal_disposition,
        "evidence_witnesses": list(upstream.evidence_witnesses),
        "residuals": list(upstream.residuals),
        "findings": list(upstream.findings),
        "coverage": upstream.coverage,
        "authority_source_admission": upstream.authority_source_admission,
        "produced_content_digest": upstream.produced_content_digest,
        "unavailable_reason": upstream.unavailable_reason,
    }


def _horizon_to_json(horizon: HorizonAssessment) -> dict[str, JsonValue]:
    return {
        "original_request_horizon": horizon.original_request_horizon,
        "assessed_label": str(horizon.assessed_label),
        "evidence_kind": str(horizon.evidence_kind),
        "evidence_refs": list(horizon.evidence_refs),
        "subject_scope": horizon.subject_scope,
        "assessor_rule": horizon.assessor_rule,
        "unresolved_or_contradicted_reasons": list(
            horizon.unresolved_or_contradicted_reasons
        ),
    }


def _invocation_to_json(invocation: InvocationRecord) -> dict[str, JsonValue]:
    return {
        "corpus_store_entrypoint": invocation.corpus_store_entrypoint,
        "read_entrypoint": invocation.read_entrypoint,
        "from_xml_entrypoint": invocation.from_xml_entrypoint,
        "ir_projection_entrypoint": invocation.ir_projection_entrypoint,
        "ir_statute_entrypoint": invocation.ir_statute_entrypoint,
        "seed_rows_entrypoint": invocation.seed_rows_entrypoint,
        "seed_nodes_entrypoint": invocation.seed_nodes_entrypoint,
        "seed_identity_entrypoint": invocation.seed_identity_entrypoint,
        "normalization_profile": invocation.normalization_profile,
        "label_postprocessor": invocation.label_postprocessor,
        "seed_label_normalization": invocation.seed_label_normalization,
        "ir_statute_id": invocation.ir_statute_id,
        "ir_statute_title": invocation.ir_statute_title,
        "supplements": list(invocation.supplements),
        "metadata": dict(invocation.metadata),
        "declared_exclusions": list(invocation.declared_exclusions),
        "not_invoked_stages": list(invocation.not_invoked_stages),
    }


def _base_to_json(base: OldBaseProduct) -> dict[str, JsonValue]:
    return {
        "kind": base.kind,
        "payload": base.payload,
        "payload_digest": base.payload_digest,
        "irnode_content_hash": base.irnode_content_hash,
        "statute_context_id": base.statute_context_id,
        "title": base.title,
        "issue_date_observation": base.issue_date_observation,
        "work_id_requested": base.work_id_requested,
        "work_identity_discrepancy": base.work_identity_discrepancy,
        "normalization_facts": list(base.normalization_facts),
        "ingest_observations": list(base.ingest_observations),
        "ingest_coverage": base.ingest_coverage,
        "base_observations": list(base.base_observations),
        "source_input_digest": base.source_input_digest,
        "unavailable_reason": base.unavailable_reason,
    }


def _seed_to_json(seed: OldSeedProduct) -> dict[str, JsonValue]:
    return {
        "kind": str(seed.kind),
        "rows": list(seed.rows),
        "row_identity_roots": list(seed.row_identity_roots),
        "vector_digest": seed.vector_digest,
        "row_count": seed.row_count,
        "linked_ir_statute_id": seed.linked_ir_statute_id,
        "linked_base_payload_digest": seed.linked_base_payload_digest,
        "timeline_account": str(seed.timeline_account),
        "effective_seed_date": str(seed.effective_seed_date),
        "enacted_seed_date": str(seed.enacted_seed_date),
        "seed_status": str(seed.seed_status),
        "unavailable_reason": seed.unavailable_reason,
    }


def _anchor_to_json(anchor: SourceToOldAnchor) -> dict[str, JsonValue]:
    return {
        "seed_row_index": anchor.seed_row_index,
        "address_projection": anchor.address_projection,
        "content_root": anchor.content_root,
        "identity_root": anchor.identity_root,
        "node_kind": anchor.node_kind,
        "node_label": anchor.node_label,
        "source_eid": anchor.source_eid,
        "anchor_status": str(anchor.anchor_status),
        "detail": anchor.detail,
    }


def _correspondence_to_json(
    correspondence: CorrespondenceRecord,
) -> dict[str, JsonValue]:
    return {
        "scope": correspondence.scope,
        "anchors": [_anchor_to_json(a) for a in correspondence.anchors],
        "unmatched_source_notes": list(correspondence.unmatched_source_notes),
        "old_only_or_outside_scope_notes": list(
            correspondence.old_only_or_outside_scope_notes
        ),
    }


def _accounting_to_json(accounting: CaptureAccounting) -> dict[str, JsonValue]:
    return {
        "requested_work_id": accounting.requested_work_id,
        "capture_profile": accounting.capture_profile,
        "overall_disposition": str(accounting.overall_disposition),
        "phase_results": [_phase_to_json(p) for p in accounting.phase_results],
    }


def capture_body_without_artifact_digest(
    capture: IndependentPredecessorCapture,
) -> dict[str, JsonValue]:
    """Project the envelope excluding its own artifact_digest field."""

    return {
        "schema": capture.schema,
        "capture_profile": capture.capture_profile,
        "capture_profile_version": capture.capture_profile_version,
        "code_commit": capture.code_commit,
        "dependency_lockfile_identity": capture.dependency_lockfile_identity,
        "work_id": capture.work_id,
        "expression_language": capture.expression_language,
        "capture_request_identity": capture.capture_request_identity,
        "execution_receipt": dict(capture.execution_receipt),
        "emission": capture.emission,
        "serving": capture.serving,
        "replay_authorized": capture.replay_authorized,
        "checked_origin": capture.checked_origin,
        "four_a": capture.four_a,
        "frozen_input_manifest": _manifest_to_json(capture.frozen_input_manifest),
        "source_basis": _source_basis_to_json(capture.source_basis),
        "upstream_source_read": _upstream_to_json(capture.upstream_source_read),
        "horizon_assessment": _horizon_to_json(capture.horizon_assessment),
        "invocation": _invocation_to_json(capture.invocation),
        "old_base_product": _base_to_json(capture.old_base_product),
        "old_seed_product": _seed_to_json(capture.old_seed_product),
        "correspondence": _correspondence_to_json(capture.correspondence),
        "accounting": _accounting_to_json(capture.accounting),
    }


def compute_artifact_digest(capture: IndependentPredecessorCapture) -> str:
    body = capture_body_without_artifact_digest(capture)
    return leaf_hash(
        DOMAIN_ARTIFACT,
        {
            "domain": DOMAIN_ENVELOPE,
            "schema": SCHEMA_ID,
            "payload": body,
        },
    )


def capture_to_jsonable(
    capture: IndependentPredecessorCapture,
) -> dict[str, JsonValue]:
    body = capture_body_without_artifact_digest(capture)
    body["artifact_digest"] = capture.artifact_digest
    return body


def encode_capture_json(capture: IndependentPredecessorCapture) -> bytes:
    """UTF-8 compact canonical JSON without trailing newline (hash preimage)."""

    return canonical_json_bytes(capture_to_jsonable(capture))


def _require_mapping(value: JsonValue, path: str) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    return cast(dict[str, JsonValue], value)


def _require_str(value: JsonValue, path: str) -> str:
    if type(value) is not str:
        raise ValueError(f"{path} must be a string")
    return value


def _require_bool(value: JsonValue, path: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{path} must be a boolean")
    return value


def _optional_str(value: JsonValue, path: str) -> str | None:
    if value is None:
        return None
    return _require_str(value, path)


def _str_tuple(value: JsonValue, path: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{path} must be an array")
    out: list[str] = []
    for i, item in enumerate(value):
        out.append(_require_str(item, f"{path}[{i}]"))
    return tuple(out)


def capture_from_jsonable(payload: Mapping[str, JsonValue]) -> IndependentPredecessorCapture:
    """Reconstruct a typed capture from its JSON projection."""

    data = dict(payload)
    _reject_unknown_keys(data, _ENVELOPE_KEYS, "envelope")
    manifest_raw = _require_mapping(data["frozen_input_manifest"], "frozen_input_manifest")
    _reject_unknown_keys(manifest_raw, _MANIFEST_KEYS, "frozen_input_manifest")
    basis_raw = _require_mapping(data["source_basis"], "source_basis")
    _reject_unknown_keys(basis_raw, _BASIS_KEYS, "source_basis")
    upstream_raw = _require_mapping(
        data["upstream_source_read"], "upstream_source_read"
    )
    _reject_unknown_keys(upstream_raw, _UPSTREAM_KEYS, "upstream_source_read")
    horizon_raw = _require_mapping(data["horizon_assessment"], "horizon_assessment")
    _reject_unknown_keys(horizon_raw, _HORIZON_KEYS, "horizon_assessment")
    invocation_raw = _require_mapping(data["invocation"], "invocation")
    _reject_unknown_keys(invocation_raw, _INVOCATION_KEYS, "invocation")
    base_raw = _require_mapping(data["old_base_product"], "old_base_product")
    _reject_unknown_keys(base_raw, _BASE_KEYS, "old_base_product")
    seed_raw = _require_mapping(data["old_seed_product"], "old_seed_product")
    _reject_unknown_keys(seed_raw, _SEED_KEYS, "old_seed_product")
    corr_raw = _require_mapping(data["correspondence"], "correspondence")
    _reject_unknown_keys(corr_raw, _CORR_KEYS, "correspondence")
    acct_raw = _require_mapping(data["accounting"], "accounting")
    _reject_unknown_keys(acct_raw, _ACCT_KEYS, "accounting")

    digest_provenance = _require_str(
        manifest_raw["digest_provenance"], "digest_provenance"
    )
    if digest_provenance not in (
        "int_p_review_precommit",
        "supplied_exact_source_premise",
    ):
        raise ValueError("unknown digest_provenance")

    phase_results: list[CapturePhaseResult] = []
    phases_raw = acct_raw["phase_results"]
    if not isinstance(phases_raw, list):
        raise ValueError("accounting.phase_results must be an array")
    for i, phase_item in enumerate(phases_raw):
        phase_map = _require_mapping(phase_item, f"phase_results[{i}]")
        _reject_unknown_keys(phase_map, _PHASE_KEYS, f"phase_results[{i}]")
        phase_results.append(
            CapturePhaseResult(
                phase=_require_str(phase_map["phase"], "phase"),
                disposition=CapturePhaseDisposition(
                    _require_str(phase_map["disposition"], "disposition")
                ),
                detail=_require_str(phase_map.get("detail", ""), "detail"),
                diagnostic_snippet=_require_str(
                    phase_map.get("diagnostic_snippet", ""),
                    "diagnostic_snippet",
                ),
            )
        )

    anchors: list[SourceToOldAnchor] = []
    anchors_raw = corr_raw["anchors"]
    if not isinstance(anchors_raw, list):
        raise ValueError("correspondence.anchors must be an array")
    for i, anchor_item in enumerate(anchors_raw):
        anchor_map = _require_mapping(anchor_item, f"anchors[{i}]")
        _reject_unknown_keys(anchor_map, _ANCHOR_KEYS, f"anchors[{i}]")
        index = anchor_map["seed_row_index"]
        if type(index) is not int:
            raise ValueError(f"anchors[{i}].seed_row_index must be int")
        anchors.append(
            SourceToOldAnchor(
                seed_row_index=index,
                address_projection=anchor_map["address_projection"],
                content_root=_require_str(anchor_map["content_root"], "content_root"),
                identity_root=_require_str(
                    anchor_map["identity_root"], "identity_root"
                ),
                node_kind=_optional_str(anchor_map.get("node_kind"), "node_kind"),
                node_label=_optional_str(anchor_map.get("node_label"), "node_label"),
                source_eid=_optional_str(anchor_map.get("source_eid"), "source_eid"),
                anchor_status=CorrespondenceStatus(
                    _require_str(anchor_map["anchor_status"], "anchor_status")
                ),
                detail=_require_str(anchor_map.get("detail", ""), "detail"),
            )
        )

    base_payload = base_raw["payload"]
    payload_dict: dict[str, JsonValue] | None
    if base_payload is None:
        payload_dict = None
    else:
        payload_dict = _require_mapping(base_payload, "old_base_product.payload")

    norm_facts_raw = base_raw["normalization_facts"]
    if not isinstance(norm_facts_raw, list):
        raise ValueError("normalization_facts must be an array")
    norm_facts = tuple(
        _require_mapping(item, f"normalization_facts[{i}]")
        for i, item in enumerate(norm_facts_raw)
    )
    ingest_obs_raw = base_raw["ingest_observations"]
    if not isinstance(ingest_obs_raw, list):
        raise ValueError("ingest_observations must be an array")
    ingest_obs = tuple(
        _require_mapping(item, f"ingest_observations[{i}]")
        for i, item in enumerate(ingest_obs_raw)
    )
    base_obs_raw = base_raw["base_observations"]
    if not isinstance(base_obs_raw, list):
        raise ValueError("base_observations must be an array")
    base_obs = tuple(
        _require_mapping(item, f"base_observations[{i}]")
        for i, item in enumerate(base_obs_raw)
    )
    coverage_raw = base_raw["ingest_coverage"]
    coverage: dict[str, JsonValue] | None
    if coverage_raw is None:
        coverage = None
    else:
        coverage = _require_mapping(coverage_raw, "ingest_coverage")

    rows_raw = seed_raw["rows"]
    if not isinstance(rows_raw, list):
        raise ValueError("old_seed_product.rows must be an array")
    rows = tuple(rows_raw)
    roots_raw = seed_raw["row_identity_roots"]
    if not isinstance(roots_raw, list):
        raise ValueError("row_identity_roots must be an array")
    row_roots = tuple(
        _require_str(item, f"row_identity_roots[{i}]")
        for i, item in enumerate(roots_raw)
    )
    row_count = seed_raw["row_count"]
    if type(row_count) is not int:
        raise ValueError("row_count must be int")

    supplements_raw = invocation_raw["supplements"]
    if not isinstance(supplements_raw, list) or supplements_raw:
        raise ValueError("invocation.supplements must be an empty array for this profile")
    metadata_raw = _require_mapping(invocation_raw["metadata"], "invocation.metadata")
    exec_receipt = _require_mapping(data["execution_receipt"], "execution_receipt")

    base_kind = _require_str(base_raw["kind"], "old_base_product.kind")
    if base_kind not in ("captured", "unavailable"):
        raise ValueError("unknown old_base_product.kind")

    custody_raw = basis_raw.get("retained_byte_custody")
    retained_custody: RetainedByteCustody | None
    if custody_raw is None:
        retained_custody = None
    else:
        custody_map = _require_mapping(custody_raw, "retained_byte_custody")
        _reject_unknown_keys(custody_map, _CUSTODY_KEYS, "retained_byte_custody")
        retained_custody = RetainedByteCustody(
            archive_path=_require_str(custody_map["archive_path"], "archive_path"),
            member_locator=_require_str(
                custody_map["member_locator"], "member_locator"
            ),
            member_content_digest=_require_str(
                custody_map["member_content_digest"], "member_content_digest"
            ),
            archive_entry_name=_optional_str(
                custody_map.get("archive_entry_name"), "archive_entry_name"
            ),
            retained_byte_digest=_require_str(
                custody_map["retained_byte_digest"], "retained_byte_digest"
            ),
        )

    use_bindings_raw = basis_raw["source_use_bindings"]
    if not isinstance(use_bindings_raw, list):
        raise ValueError("source_use_bindings must be an array")
    use_bindings: list[SourceUseBinding] = []
    for i, item in enumerate(use_bindings_raw):
        use_map = _require_mapping(item, f"source_use_bindings[{i}]")
        _reject_unknown_keys(use_map, _SOURCE_USE_KEYS, f"source_use_bindings[{i}]")
        use_kind = _require_str(use_map["use_kind"], "use_kind")
        if use_kind not in ("metadata", "body_structure", "body_text"):
            raise ValueError(f"unknown source_use_bindings[{i}].use_kind")
        use_bindings.append(
            SourceUseBinding(
                use_kind=cast(
                    Literal["metadata", "body_structure", "body_text"],
                    use_kind,
                ),
                content_digest=_require_str(
                    use_map["content_digest"], "content_digest"
                ),
                locator=_optional_str(use_map.get("locator"), "locator"),
                binding_note=_require_str(use_map["binding_note"], "binding_note"),
            )
        )

    upstream_kind = _require_str(upstream_raw["kind"], "upstream_source_read.kind")
    if upstream_kind not in ("retained", "unavailable"):
        raise ValueError("unknown upstream_source_read.kind")
    claim_raw = upstream_raw.get("claim")
    claim_dict: dict[str, JsonValue] | None
    if claim_raw is None:
        claim_dict = None
    else:
        claim_dict = _require_mapping(claim_raw, "upstream_source_read.claim")
    evidence_raw = upstream_raw["evidence_witnesses"]
    if not isinstance(evidence_raw, list):
        raise ValueError("upstream_source_read.evidence_witnesses must be an array")
    evidence_witnesses = tuple(
        _require_mapping(item, f"evidence_witnesses[{i}]")
        for i, item in enumerate(evidence_raw)
    )
    residuals_raw = upstream_raw["residuals"]
    if not isinstance(residuals_raw, list):
        raise ValueError("upstream_source_read.residuals must be an array")
    residuals = tuple(
        _require_mapping(item, f"residuals[{i}]")
        for i, item in enumerate(residuals_raw)
    )
    findings_raw = upstream_raw["findings"]
    if not isinstance(findings_raw, list):
        raise ValueError("upstream_source_read.findings must be an array")
    findings = tuple(
        _require_mapping(item, f"findings[{i}]")
        for i, item in enumerate(findings_raw)
    )
    coverage_up_raw = upstream_raw.get("coverage")
    coverage_up: dict[str, JsonValue] | None
    if coverage_up_raw is None:
        coverage_up = None
    else:
        coverage_up = _require_mapping(coverage_up_raw, "upstream_source_read.coverage")
    admission_raw = upstream_raw.get("authority_source_admission")
    admission: dict[str, JsonValue] | None
    if admission_raw is None:
        admission = None
    else:
        admission = _require_mapping(
            admission_raw, "upstream_source_read.authority_source_admission"
        )
    upstream = UpstreamSourceReadProjection(
        kind=cast(Literal["retained", "unavailable"], upstream_kind),
        producer_id=_optional_str(upstream_raw.get("producer_id"), "producer_id"),
        producer_revision=_optional_str(
            upstream_raw.get("producer_revision"), "producer_revision"
        ),
        claim=claim_dict,
        terminal_disposition=_optional_str(
            upstream_raw.get("terminal_disposition"), "terminal_disposition"
        ),
        evidence_witnesses=evidence_witnesses,
        residuals=residuals,
        findings=findings,
        coverage=coverage_up,
        authority_source_admission=admission,
        produced_content_digest=_optional_str(
            upstream_raw.get("produced_content_digest"),
            "produced_content_digest",
        ),
        unavailable_reason=_require_str(
            upstream_raw.get("unavailable_reason", ""), "unavailable_reason"
        ),
    )

    capture = IndependentPredecessorCapture(
        schema=_require_str(data["schema"], "schema"),
        capture_profile=_require_str(data["capture_profile"], "capture_profile"),
        capture_profile_version=_require_str(
            data["capture_profile_version"], "capture_profile_version"
        ),
        code_commit=_require_str(data["code_commit"], "code_commit"),
        dependency_lockfile_identity=_require_str(
            data["dependency_lockfile_identity"], "dependency_lockfile_identity"
        ),
        work_id=_require_str(data["work_id"], "work_id"),
        expression_language=_require_str(
            data["expression_language"], "expression_language"
        ),
        capture_request_identity=_require_str(
            data["capture_request_identity"], "capture_request_identity"
        ),
        execution_receipt=exec_receipt,
        emission=_require_str(data["emission"], "emission"),
        serving=_require_bool(data["serving"], "serving"),
        replay_authorized=_require_bool(
            data["replay_authorized"], "replay_authorized"
        ),
        checked_origin=_require_str(data["checked_origin"], "checked_origin"),
        four_a=_require_str(data["four_a"], "four_a"),
        frozen_input_manifest=FrozenInputManifest(
            purpose=_require_str(manifest_raw["purpose"], "purpose"),
            work_id=_require_str(manifest_raw["work_id"], "work_id"),
            expected_content_digest=_require_str(
                manifest_raw["expected_content_digest"], "expected_content_digest"
            ),
            expression_language=_require_str(
                manifest_raw["expression_language"], "expression_language"
            ),
            expression_role_premise=_require_str(
                manifest_raw["expression_role_premise"],
                "expression_role_premise",
            ),
            revision_alias=_require_str(
                manifest_raw["revision_alias"], "revision_alias"
            ),
            precommit_record_reference=_require_str(
                manifest_raw["precommit_record_reference"],
                "precommit_record_reference",
            ),
            precommit_digest=_require_str(
                manifest_raw["precommit_digest"], "precommit_digest"
            ),
            digest_provenance=cast(
                Literal[
                    "int_p_review_precommit",
                    "supplied_exact_source_premise",
                ],
                digest_provenance,
            ),
            transparent_cache_only=_require_bool(
                manifest_raw["transparent_cache_only"], "transparent_cache_only"
            ),
            corpus_readonly=_require_bool(
                manifest_raw["corpus_readonly"], "corpus_readonly"
            ),
        ),
        source_basis=SourceBasisRecord(
            basis_kind=SourceBasisKind(
                _require_str(basis_raw["basis_kind"], "basis_kind")
            ),
            work_id=_require_str(basis_raw["work_id"], "work_id"),
            claimed_revision_id=_require_str(
                basis_raw["claimed_revision_id"], "claimed_revision_id"
            ),
            revision_label_origin=_require_str(
                basis_raw["revision_label_origin"], "revision_label_origin"
            ),
            expected_content_digest=_require_str(
                basis_raw["expected_content_digest"], "expected_content_digest"
            ),
            observed_content_digest=_optional_str(
                basis_raw.get("observed_content_digest"),
                "observed_content_digest",
            ),
            read_owner=_require_str(basis_raw["read_owner"], "read_owner"),
            read_disposition=_require_str(
                basis_raw["read_disposition"], "read_disposition"
            ),
            provider_profile_id=_optional_str(
                basis_raw.get("provider_profile_id"), "provider_profile_id"
            ),
            source_role_observed=_optional_str(
                basis_raw.get("source_role_observed"), "source_role_observed"
            ),
            locator=_optional_str(basis_raw.get("locator"), "locator"),
            source_lane=_optional_str(basis_raw.get("source_lane"), "source_lane"),
            bytes_retained=_require_bool(
                basis_raw["bytes_retained"], "bytes_retained"
            ),
            retained_byte_custody=retained_custody,
            source_use_bindings=tuple(use_bindings),
            missing_selection_obligations=_str_tuple(
                basis_raw["missing_selection_obligations"],
                "missing_selection_obligations",
            ),
        ),
        upstream_source_read=upstream,
        horizon_assessment=HorizonAssessment(
            original_request_horizon=_require_str(
                horizon_raw["original_request_horizon"],
                "original_request_horizon",
            ),
            assessed_label=AssessedSourceHorizon(
                _require_str(horizon_raw["assessed_label"], "assessed_label")
            ),
            evidence_kind=HorizonEvidenceKind(
                _require_str(horizon_raw["evidence_kind"], "evidence_kind")
            ),
            evidence_refs=_str_tuple(horizon_raw["evidence_refs"], "evidence_refs"),
            subject_scope=_require_str(horizon_raw["subject_scope"], "subject_scope"),
            assessor_rule=_require_str(horizon_raw["assessor_rule"], "assessor_rule"),
            unresolved_or_contradicted_reasons=_str_tuple(
                horizon_raw["unresolved_or_contradicted_reasons"],
                "unresolved_or_contradicted_reasons",
            ),
        ),
        invocation=InvocationRecord(
            corpus_store_entrypoint=_require_str(
                invocation_raw["corpus_store_entrypoint"],
                "corpus_store_entrypoint",
            ),
            read_entrypoint=_require_str(
                invocation_raw["read_entrypoint"], "read_entrypoint"
            ),
            from_xml_entrypoint=_require_str(
                invocation_raw["from_xml_entrypoint"], "from_xml_entrypoint"
            ),
            ir_projection_entrypoint=_require_str(
                invocation_raw["ir_projection_entrypoint"],
                "ir_projection_entrypoint",
            ),
            ir_statute_entrypoint=_require_str(
                invocation_raw["ir_statute_entrypoint"], "ir_statute_entrypoint"
            ),
            seed_rows_entrypoint=_require_str(
                invocation_raw["seed_rows_entrypoint"], "seed_rows_entrypoint"
            ),
            seed_nodes_entrypoint=_require_str(
                invocation_raw["seed_nodes_entrypoint"], "seed_nodes_entrypoint"
            ),
            seed_identity_entrypoint=_require_str(
                invocation_raw["seed_identity_entrypoint"],
                "seed_identity_entrypoint",
            ),
            normalization_profile=_require_str(
                invocation_raw["normalization_profile"], "normalization_profile"
            ),
            label_postprocessor=_require_str(
                invocation_raw["label_postprocessor"], "label_postprocessor"
            ),
            seed_label_normalization=_require_str(
                invocation_raw["seed_label_normalization"],
                "seed_label_normalization",
            ),
            ir_statute_id=_require_str(
                invocation_raw["ir_statute_id"], "ir_statute_id"
            ),
            ir_statute_title=_require_str(
                invocation_raw["ir_statute_title"], "ir_statute_title"
            ),
            supplements=(),
            metadata=metadata_raw,
            declared_exclusions=_str_tuple(
                invocation_raw["declared_exclusions"], "declared_exclusions"
            ),
            not_invoked_stages=_str_tuple(
                invocation_raw["not_invoked_stages"], "not_invoked_stages"
            ),
        ),
        old_base_product=OldBaseProduct(
            kind=cast(Literal["captured", "unavailable"], base_kind),
            payload=payload_dict,
            payload_digest=_optional_str(
                base_raw.get("payload_digest"), "payload_digest"
            ),
            irnode_content_hash=_optional_str(
                base_raw.get("irnode_content_hash"), "irnode_content_hash"
            ),
            statute_context_id=_optional_str(
                base_raw.get("statute_context_id"), "statute_context_id"
            ),
            title=_optional_str(base_raw.get("title"), "title"),
            issue_date_observation=_optional_str(
                base_raw.get("issue_date_observation"), "issue_date_observation"
            ),
            work_id_requested=_require_str(
                base_raw["work_id_requested"], "work_id_requested"
            ),
            work_identity_discrepancy=_require_bool(
                base_raw["work_identity_discrepancy"],
                "work_identity_discrepancy",
            ),
            normalization_facts=norm_facts,
            ingest_observations=ingest_obs,
            ingest_coverage=coverage,
            base_observations=base_obs,
            source_input_digest=_optional_str(
                base_raw.get("source_input_digest"), "source_input_digest"
            ),
            unavailable_reason=_require_str(
                base_raw.get("unavailable_reason", ""), "unavailable_reason"
            ),
        ),
        old_seed_product=OldSeedProduct(
            kind=SeedProductKind(_require_str(seed_raw["kind"], "kind")),
            rows=rows,
            row_identity_roots=row_roots,
            vector_digest=_optional_str(
                seed_raw.get("vector_digest"), "vector_digest"
            ),
            row_count=row_count,
            linked_ir_statute_id=_optional_str(
                seed_raw.get("linked_ir_statute_id"), "linked_ir_statute_id"
            ),
            linked_base_payload_digest=_optional_str(
                seed_raw.get("linked_base_payload_digest"),
                "linked_base_payload_digest",
            ),
            timeline_account=SeedDateState(
                _require_str(seed_raw["timeline_account"], "timeline_account")
            ),
            effective_seed_date=SeedDateState(
                _require_str(seed_raw["effective_seed_date"], "effective_seed_date")
            ),
            enacted_seed_date=SeedDateState(
                _require_str(seed_raw["enacted_seed_date"], "enacted_seed_date")
            ),
            seed_status=SeedDateState(
                _require_str(seed_raw["seed_status"], "seed_status")
            ),
            unavailable_reason=_require_str(
                seed_raw.get("unavailable_reason", ""), "unavailable_reason"
            ),
        ),
        correspondence=CorrespondenceRecord(
            scope=_require_str(corr_raw["scope"], "scope"),
            anchors=tuple(anchors),
            unmatched_source_notes=_str_tuple(
                corr_raw["unmatched_source_notes"], "unmatched_source_notes"
            ),
            old_only_or_outside_scope_notes=_str_tuple(
                corr_raw["old_only_or_outside_scope_notes"],
                "old_only_or_outside_scope_notes",
            ),
        ),
        accounting=CaptureAccounting(
            requested_work_id=_require_str(
                acct_raw["requested_work_id"], "requested_work_id"
            ),
            capture_profile=_require_str(
                acct_raw["capture_profile"], "capture_profile"
            ),
            overall_disposition=CaptureOverallDisposition(
                _require_str(acct_raw["overall_disposition"], "overall_disposition")
            ),
            phase_results=tuple(phase_results),
        ),
        artifact_digest=_require_str(data["artifact_digest"], "artifact_digest"),
    )
    return capture
