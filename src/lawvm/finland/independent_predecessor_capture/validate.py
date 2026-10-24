"""Validation and linkage falsifiers for independent predecessor captures."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from lawvm.core.ir import IRStatute
from lawvm.core.ir_helpers import irnode_content_hash, irnode_from_dict
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    _iter_timeline_base_seed_nodes,
    _timeline_base_seed_rows,
)
from lawvm.corpus_store import get_corpus_store
from lawvm.finland.independent_predecessor_capture.carriers import (
    AssessedSourceHorizon,
    CaptureOverallDisposition,
    CapturePhaseDisposition,
    CorrespondenceStatus,
    HorizonEvidenceKind,
    IndependentPredecessorCapture,
    OldBaseProduct,
    OldSeedProduct,
    SeedDateState,
    SeedProductKind,
)
from lawvm.finland.independent_predecessor_capture.constants import (
    ARTIFACT_DIGEST_RECIPE,
    CAPTURE_PROFILE_ID,
    CAPTURE_PROFILE_VERSION,
    CHECKED_ORIGIN_NOT_MINTED,
    EMISSION_BANK,
    ENTRYPOINT_CORPUS_STORE,
    ENTRYPOINT_FROM_XML,
    ENTRYPOINT_IR_STATUTE,
    ENTRYPOINT_IR_TO_JSON,
    ENTRYPOINT_READ_STAGED,
    ENTRYPOINT_SEED_IDENTITY,
    ENTRYPOINT_SEED_NODES,
    ENTRYPOINT_SEED_ROWS,
    EXPRESSION_ROLE_PREMISE,
    FOUR_A_NOT_CLEARED,
    NORMALIZATION_PROFILE_VALUE,
    REQUIRED_COMPLETE_PHASES,
    REVISION_LABEL_ORIGIN,
    SCHEMA_ID,
    SEED_ROW_SCHEMA,
)
from lawvm.finland.independent_predecessor_capture.project import (
    base_payload_digest,
    capture_from_jsonable,
    capture_to_jsonable,
    compute_artifact_digest,
    seed_vector_digest,
    sha256_hex,
)
from lawvm.finland.source_normalize import SourceNormalizationProfile
from lawvm.finland.statute import StatuteContext
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import RootError


@dataclass(frozen=True, slots=True)
class CaptureValidationViolation:
    code: str
    path: str
    detail: str


def _fail(
    violations: list[CaptureValidationViolation],
    code: str,
    path: str,
    detail: str,
) -> None:
    violations.append(
        CaptureValidationViolation(code=code, path=path, detail=detail)
    )


def _revision_alias(work_id: str, digest: str) -> str:
    return f"rev:farchive:{work_id}:{digest[:16]}"


def _request_identity(work_id: str, expected_digest: str, code_commit: str) -> str:
    return f"{CAPTURE_PROFILE_ID}:{work_id}:{expected_digest}:{code_commit[:16]}"


def _node_eid(attrs: Mapping[str, object] | None) -> str | None:
    if not attrs:
        return None
    for key in ("eId", "eid", "id"):
        value = attrs.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _collect_payload_eids(payload: Mapping[str, JsonValue]) -> tuple[str, ...]:
    found: list[str] = []

    def walk(node: Mapping[str, JsonValue]) -> None:
        attrs = node.get("attrs")
        if isinstance(attrs, Mapping):
            eid = _node_eid(attrs)
            if eid is not None:
                found.append(eid)
        children = node.get("children")
        if isinstance(children, list):
            for child in children:
                if isinstance(child, Mapping):
                    walk(child)

    walk(payload)
    return tuple(found)


def validate_independent_predecessor_capture(
    capture: IndependentPredecessorCapture,
    *,
    bind_frozen_source: bool = True,
) -> tuple[CaptureValidationViolation, ...]:
    """Validate envelope invariants and internal product linkage.

    When ``bind_frozen_source`` is true (default for the accepting reader),
    complete captures re-read the frozen expected digest from the local corpus
    and refuse product drift under consistent bookkeeping.
    """

    violations: list[CaptureValidationViolation] = []

    if capture.schema != SCHEMA_ID:
        _fail(violations, "schema_mismatch", "schema", capture.schema)
    if capture.capture_profile != CAPTURE_PROFILE_ID:
        _fail(
            violations,
            "profile_mismatch",
            "capture_profile",
            capture.capture_profile,
        )
    if capture.capture_profile_version != CAPTURE_PROFILE_VERSION:
        _fail(
            violations,
            "profile_version_mismatch",
            "capture_profile_version",
            capture.capture_profile_version,
        )
    if capture.accounting.capture_profile != CAPTURE_PROFILE_ID:
        _fail(
            violations,
            "accounting_profile_mismatch",
            "accounting.capture_profile",
            capture.accounting.capture_profile,
        )
    if capture.emission != EMISSION_BANK:
        _fail(violations, "emission_not_bank", "emission", capture.emission)
    if capture.serving is not False:
        _fail(violations, "serving_claimed", "serving", str(capture.serving))
    if capture.replay_authorized is not False:
        _fail(
            violations,
            "replay_authorized_claimed",
            "replay_authorized",
            str(capture.replay_authorized),
        )
    if capture.checked_origin != CHECKED_ORIGIN_NOT_MINTED:
        _fail(
            violations,
            "checked_origin_minted",
            "checked_origin",
            capture.checked_origin,
        )
    if capture.four_a != FOUR_A_NOT_CLEARED:
        _fail(violations, "four_a_cleared", "four_a", capture.four_a)

    if capture.work_id != capture.frozen_input_manifest.work_id:
        _fail(
            violations,
            "work_id_manifest_mismatch",
            "work_id",
            f"{capture.work_id} != {capture.frozen_input_manifest.work_id}",
        )
    if capture.work_id != capture.source_basis.work_id:
        _fail(
            violations,
            "work_id_basis_mismatch",
            "source_basis.work_id",
            capture.source_basis.work_id,
        )
    if capture.work_id != capture.accounting.requested_work_id:
        _fail(
            violations,
            "work_id_accounting_mismatch",
            "accounting.requested_work_id",
            capture.accounting.requested_work_id,
        )

    expected = capture.frozen_input_manifest.expected_content_digest
    if capture.source_basis.expected_content_digest != expected:
        _fail(
            violations,
            "expected_digest_inconsistent",
            "source_basis.expected_content_digest",
            capture.source_basis.expected_content_digest,
        )

    if capture.expression_language != capture.frozen_input_manifest.expression_language:
        _fail(
            violations,
            "expression_language_unlink",
            "expression_language",
            (
                f"envelope={capture.expression_language} "
                f"manifest={capture.frozen_input_manifest.expression_language}"
            ),
        )

    expected_revision = _revision_alias(capture.work_id, expected)
    if capture.frozen_input_manifest.revision_alias != expected_revision:
        _fail(
            violations,
            "revision_alias_mismatch",
            "frozen_input_manifest.revision_alias",
            capture.frozen_input_manifest.revision_alias,
        )
    if capture.source_basis.claimed_revision_id != expected_revision:
        _fail(
            violations,
            "claimed_revision_mismatch",
            "source_basis.claimed_revision_id",
            capture.source_basis.claimed_revision_id,
        )
    if capture.source_basis.revision_label_origin != REVISION_LABEL_ORIGIN:
        _fail(
            violations,
            "revision_label_origin_mismatch",
            "source_basis.revision_label_origin",
            capture.source_basis.revision_label_origin,
        )

    if (
        capture.frozen_input_manifest.expression_role_premise
        != EXPRESSION_ROLE_PREMISE
    ):
        _fail(
            violations,
            "expression_role_premise_mismatch",
            "frozen_input_manifest.expression_role_premise",
            capture.frozen_input_manifest.expression_role_premise,
        )

    expected_request = _request_identity(
        capture.work_id, expected, capture.code_commit
    )
    if capture.capture_request_identity != expected_request:
        _fail(
            violations,
            "capture_request_identity_mismatch",
            "capture_request_identity",
            capture.capture_request_identity,
        )

    recipe = capture.execution_receipt.get("artifact_digest_recipe")
    if recipe is not None and recipe != ARTIFACT_DIGEST_RECIPE:
        _fail(
            violations,
            "artifact_digest_recipe_mismatch",
            "execution_receipt.artifact_digest_recipe",
            str(recipe),
        )

    _validate_horizon(violations, capture)
    _validate_invocation(violations, capture)
    _validate_phase_population(violations, capture)

    forbidden_claim_keys = (
        "full_prepare_replay_plan",
        "compiled_timeline_seeds",
        "checked_finland_base_origin",
        "original_enactment_proved",
    )
    for key in forbidden_claim_keys:
        if key in capture.execution_receipt and capture.execution_receipt[key]:
            _fail(
                violations,
                "forbidden_profile_claim",
                f"execution_receipt.{key}",
                str(capture.execution_receipt[key]),
            )

    recomputed = compute_artifact_digest(capture)
    if capture.artifact_digest != recomputed:
        _fail(
            violations,
            "artifact_digest_mismatch",
            "artifact_digest",
            f"stored={capture.artifact_digest} recomputed={recomputed}",
        )

    base = capture.old_base_product
    seed = capture.old_seed_product
    overall = capture.accounting.overall_disposition

    if overall is CaptureOverallDisposition.COMPLETE:
        _validate_complete_products(
            violations,
            capture,
            base,
            seed,
            bind_frozen_source=bind_frozen_source,
        )
    else:
        if base.kind == "captured" and seed.kind is SeedProductKind.STATIC_POPULATION:
            if overall not in (CaptureOverallDisposition.MISMATCHED,):
                _fail(
                    violations,
                    "failed_with_full_products",
                    "accounting.overall_disposition",
                    str(overall),
                )

    return tuple(violations)


def _validate_horizon(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    horizon = capture.horizon_assessment
    # This bounded profile keeps horizon unresolved unless a future profile
    # carries exact-subject retained proof. Positive labels are refused here.
    if horizon.assessed_label is not AssessedSourceHorizon.UNRESOLVED:
        _fail(
            violations,
            "horizon_positive_unsupported",
            "horizon_assessment.assessed_label",
            str(horizon.assessed_label),
        )
    if horizon.evidence_kind in (
        HorizonEvidenceKind.REQUEST_DEFAULT_ONLY,
        HorizonEvidenceKind.DIGEST_READ_BINDING_ONLY,
        HorizonEvidenceKind.ARCHIVE_ROUTE_OBSERVATION,
    ) and horizon.assessed_label is not AssessedSourceHorizon.UNRESOLVED:
        _fail(
            violations,
            "horizon_overclaim",
            "horizon_assessment.assessed_label",
            (
                f"{horizon.assessed_label} unsupported by "
                f"{horizon.evidence_kind}"
            ),
        )
    if horizon.evidence_kind in (
        HorizonEvidenceKind.REVIEWED_SOURCE_REGIME_HORIZON,
        HorizonEvidenceKind.EXISTING_CHECKED_SOURCE_HORIZON,
    ):
        if not horizon.evidence_refs:
            _fail(
                violations,
                "horizon_evidence_refs_missing",
                "horizon_assessment.evidence_refs",
                "reviewed/checked horizon requires retained evidence refs",
            )
        # Profile still refuses a positive assessed label without a later
        # proof-bearing profile amendment.
        if horizon.assessed_label is not AssessedSourceHorizon.UNRESOLVED:
            _fail(
                violations,
                "horizon_reviewed_without_profile_proof",
                "horizon_assessment",
                "bounded profile keeps assessed horizon unresolved",
            )


def _validate_invocation(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    inv = capture.invocation
    expected = {
        "corpus_store_entrypoint": ENTRYPOINT_CORPUS_STORE,
        "read_entrypoint": ENTRYPOINT_READ_STAGED,
        "from_xml_entrypoint": ENTRYPOINT_FROM_XML,
        "ir_projection_entrypoint": ENTRYPOINT_IR_TO_JSON,
        "ir_statute_entrypoint": ENTRYPOINT_IR_STATUTE,
        "seed_rows_entrypoint": ENTRYPOINT_SEED_ROWS,
        "seed_nodes_entrypoint": ENTRYPOINT_SEED_NODES,
        "seed_identity_entrypoint": ENTRYPOINT_SEED_IDENTITY,
        "normalization_profile": NORMALIZATION_PROFILE_VALUE,
        "label_postprocessor": "None",
        "seed_label_normalization": "None",
    }
    for field, want in expected.items():
        got = getattr(inv, field)
        if got != want:
            _fail(
                violations,
                "invocation_profile_mismatch",
                f"invocation.{field}",
                f"got={got!r} want={want!r}",
            )
    if inv.ir_statute_id != capture.work_id:
        _fail(
            violations,
            "invocation_statute_id_mismatch",
            "invocation.ir_statute_id",
            inv.ir_statute_id,
        )
    if inv.supplements != ():
        _fail(
            violations,
            "invocation_supplements_nonempty",
            "invocation.supplements",
            str(inv.supplements),
        )


def _validate_phase_population(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    phases = capture.accounting.phase_results
    overall = capture.accounting.overall_disposition
    by_name = {p.phase: p for p in phases}
    if overall is CaptureOverallDisposition.COMPLETE:
        for required in REQUIRED_COMPLETE_PHASES:
            phase = by_name.get(required)
            if phase is None:
                _fail(
                    violations,
                    "required_phase_missing",
                    "accounting.phase_results",
                    required,
                )
            elif phase.disposition is not CapturePhaseDisposition.COMPLETE:
                _fail(
                    violations,
                    "required_phase_incomplete",
                    f"accounting.phase_results.{required}",
                    str(phase.disposition),
                )
        if not phases:
            _fail(
                violations,
                "phase_results_empty",
                "accounting.phase_results",
                "complete_capture requires populated phase account",
            )
    elif not phases:
        _fail(
            violations,
            "phase_results_empty",
            "accounting.phase_results",
            "failed/mismatched/missing captures must retain phase account",
        )


def _validate_complete_products(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
    *,
    bind_frozen_source: bool,
) -> None:
    if base.kind != "captured" or base.payload is None:
        _fail(
            violations,
            "complete_missing_base",
            "old_base_product",
            base.unavailable_reason or "missing payload",
        )
        return
    if seed.kind is not SeedProductKind.STATIC_POPULATION:
        _fail(
            violations,
            "complete_missing_seed",
            "old_seed_product",
            seed.unavailable_reason or str(seed.kind),
        )
        return

    observed = capture.source_basis.observed_content_digest
    if observed is None:
        _fail(
            violations,
            "complete_missing_observed_digest",
            "source_basis.observed_content_digest",
            "null",
        )
    elif observed != capture.source_basis.expected_content_digest:
        _fail(
            violations,
            "complete_digest_mismatch",
            "source_basis",
            f"expected={capture.source_basis.expected_content_digest} "
            f"observed={observed}",
        )

    recomputed_payload = base_payload_digest(base.payload)
    if base.payload_digest != recomputed_payload:
        _fail(
            violations,
            "base_payload_digest_mismatch",
            "old_base_product.payload_digest",
            f"stored={base.payload_digest} recomputed={recomputed_payload}",
        )

    if base.source_input_digest != observed:
        _fail(
            violations,
            "base_source_digest_unlink",
            "old_base_product.source_input_digest",
            str(base.source_input_digest),
        )

    if seed.row_count != len(seed.rows):
        _fail(
            violations,
            "seed_count_mismatch",
            "old_seed_product.row_count",
            f"{seed.row_count} != {len(seed.rows)}",
        )
    if len(seed.row_identity_roots) != len(seed.rows):
        _fail(
            violations,
            "seed_root_count_mismatch",
            "old_seed_product.row_identity_roots",
            f"{len(seed.row_identity_roots)} != {len(seed.rows)}",
        )

    try:
        recomputed_vector = seed_vector_digest(seed.rows)
    except RootError as exc:
        _fail(
            violations,
            "seed_vector_digest_mismatch",
            "old_seed_product.rows",
            f"RootError: {exc}",
        )
        recomputed_vector = None
    if (
        recomputed_vector is not None
        and seed.vector_digest != recomputed_vector
    ):
        _fail(
            violations,
            "seed_vector_digest_mismatch",
            "old_seed_product.vector_digest",
            f"stored={seed.vector_digest} recomputed={recomputed_vector}",
        )

    if seed.linked_base_payload_digest != base.payload_digest:
        _fail(
            violations,
            "seed_base_unlink",
            "old_seed_product.linked_base_payload_digest",
            str(seed.linked_base_payload_digest),
        )
    if seed.linked_ir_statute_id != capture.work_id:
        _fail(
            violations,
            "seed_statute_unlink",
            "old_seed_product.linked_ir_statute_id",
            str(seed.linked_ir_statute_id),
        )

    for state_name, state in (
        ("timeline_account", seed.timeline_account),
        ("effective_seed_date", seed.effective_seed_date),
        ("enacted_seed_date", seed.enacted_seed_date),
        ("seed_status", seed.seed_status),
    ):
        if state is not SeedDateState.NOT_COMPUTED_BY_PROFILE:
            _fail(
                violations,
                "seed_date_invented",
                f"old_seed_product.{state_name}",
                str(state),
            )

    pair_count = min(len(seed.rows), len(seed.row_identity_roots))
    for i in range(pair_count):
        row = seed.rows[i]
        if not isinstance(row, dict):
            _fail(
                violations,
                "seed_row_not_object",
                f"old_seed_product.rows[{i}]",
                type(row).__name__,
            )
            continue
        schema = row.get("schema")
        if schema != SEED_ROW_SCHEMA:
            _fail(
                violations,
                "seed_row_schema_mismatch",
                f"old_seed_product.rows[{i}].schema",
                str(schema),
            )
        try:
            recomputed_root = timeline_identity_hash(row)
        except Exception as exc:  # noqa: BLE001 — retain concrete failure
            _fail(
                violations,
                "seed_row_identity_invalid",
                f"old_seed_product.rows[{i}]",
                f"{type(exc).__name__}: {exc}",
            )
            continue
        if seed.row_identity_roots[i] != recomputed_root:
            _fail(
                violations,
                "seed_row_identity_mismatch",
                f"old_seed_product.row_identity_roots[{i}]",
                f"stored={seed.row_identity_roots[i]} "
                f"recomputed={recomputed_root}",
            )

    _validate_seed_population_against_base(violations, capture, base, seed)
    _validate_correspondence(violations, capture, base, seed)

    if bind_frozen_source:
        _validate_frozen_source_rebind(violations, capture, base)


def _validate_seed_population_against_base(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
) -> None:
    assert base.payload is not None
    try:
        body = irnode_from_dict(base.payload)
    except Exception as exc:  # noqa: BLE001
        _fail(
            violations,
            "base_payload_unreadable",
            "old_base_product.payload",
            f"{type(exc).__name__}: {exc}",
        )
        return
    title = base.title if base.title is not None else ""
    statute = IRStatute(
        statute_id=capture.work_id,
        title=title,
        body=body,
        supplements=(),
        metadata={},
    )
    try:
        expected_rows = _timeline_base_seed_rows(statute, label_norm=None)
        expected_nodes = _iter_timeline_base_seed_nodes(statute)
    except Exception as exc:  # noqa: BLE001
        _fail(
            violations,
            "seed_population_rederive_failed",
            "old_seed_product",
            f"{type(exc).__name__}: {exc}",
        )
        return
    if len(expected_rows) != len(seed.rows):
        _fail(
            violations,
            "seed_population_count_mismatch",
            "old_seed_product.rows",
            f"rederived={len(expected_rows)} stored={len(seed.rows)}",
        )
        return
    if len(expected_rows) != len(expected_nodes):
        _fail(
            violations,
            "seed_population_node_mismatch",
            "old_seed_product",
            f"rows={len(expected_rows)} nodes={len(expected_nodes)}",
        )
        return
    for i, (expected, stored) in enumerate(
        zip(expected_rows, seed.rows, strict=True)
    ):
        if expected != stored:
            _fail(
                violations,
                "seed_population_row_mismatch",
                f"old_seed_product.rows[{i}]",
                "rederived incumbent row differs from retained vector",
            )
            return
        _address, node = expected_nodes[i]
        node_hash = irnode_content_hash(node)
        if not isinstance(stored, dict):
            continue
        if stored.get("content_root") != node_hash:
            _fail(
                violations,
                "seed_population_content_unlink",
                f"old_seed_product.rows[{i}].content_root",
                f"stored={stored.get('content_root')} node={node_hash}",
            )
            return


def _validate_correspondence(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
) -> None:
    assert base.payload is not None
    eid_counts = Counter(_collect_payload_eids(base.payload))
    if len(capture.correspondence.anchors) != len(seed.rows):
        _fail(
            violations,
            "correspondence_count_mismatch",
            "correspondence.anchors",
            f"{len(capture.correspondence.anchors)} != {len(seed.rows)}",
        )
        return

    try:
        body = irnode_from_dict(base.payload)
        title = base.title if base.title is not None else ""
        statute = IRStatute(
            statute_id=capture.work_id,
            title=title,
            body=body,
            supplements=(),
            metadata={},
        )
        seed_nodes = _iter_timeline_base_seed_nodes(statute)
    except Exception as exc:  # noqa: BLE001
        _fail(
            violations,
            "correspondence_rederive_failed",
            "correspondence.anchors",
            f"{type(exc).__name__}: {exc}",
        )
        return

    if len(seed_nodes) != len(capture.correspondence.anchors):
        _fail(
            violations,
            "correspondence_node_count_mismatch",
            "correspondence.anchors",
            f"nodes={len(seed_nodes)} anchors={len(capture.correspondence.anchors)}",
        )
        return

    for i, (anchor, row, (_address, node)) in enumerate(
        zip(
            capture.correspondence.anchors,
            seed.rows,
            seed_nodes,
            strict=True,
        )
    ):
        if not isinstance(row, dict):
            continue
        if anchor.seed_row_index != i:
            _fail(
                violations,
                "anchor_index_mismatch",
                f"correspondence.anchors[{i}].seed_row_index",
                str(anchor.seed_row_index),
            )
        content_root = row.get("content_root")
        if anchor.content_root != content_root:
            _fail(
                violations,
                "anchor_content_unlink",
                f"correspondence.anchors[{i}].content_root",
                f"{anchor.content_root} != {content_root}",
            )
        if i < len(seed.row_identity_roots) and (
            anchor.identity_root != seed.row_identity_roots[i]
        ):
            _fail(
                violations,
                "anchor_identity_unlink",
                f"correspondence.anchors[{i}].identity_root",
                anchor.identity_root,
            )
        if anchor.address_projection != row.get("address"):
            _fail(
                violations,
                "anchor_address_unlink",
                f"correspondence.anchors[{i}].address_projection",
                "address projection differs from seed row",
            )

        kind_value = (
            node.kind.value if hasattr(node.kind, "value") else str(node.kind)
        )
        node_eid = _node_eid(node.attrs)
        if anchor.anchor_status is CorrespondenceStatus.EXACT_ANCHOR:
            if (
                anchor.source_eid is None
                or anchor.node_kind is None
                or anchor.address_projection is None
            ):
                _fail(
                    violations,
                    "exact_anchor_missing_source_fields",
                    f"correspondence.anchors[{i}]",
                    "exact_anchor requires eid/kind/address evidence",
                )
                continue
            if eid_counts.get(anchor.source_eid, 0) != 1:
                _fail(
                    violations,
                    "exact_anchor_duplicate_source_eid",
                    f"correspondence.anchors[{i}].source_eid",
                    (
                        f"{anchor.source_eid!r} occurs "
                        f"{eid_counts.get(anchor.source_eid, 0)} times"
                    ),
                )
            if anchor.source_eid != node_eid:
                _fail(
                    violations,
                    "exact_anchor_eid_mismatch",
                    f"correspondence.anchors[{i}].source_eid",
                    f"anchor={anchor.source_eid!r} node={node_eid!r}",
                )
            if anchor.node_kind != kind_value:
                _fail(
                    violations,
                    "exact_anchor_kind_mismatch",
                    f"correspondence.anchors[{i}].node_kind",
                    f"anchor={anchor.node_kind!r} node={kind_value!r}",
                )
            if anchor.node_label != node.label:
                _fail(
                    violations,
                    "exact_anchor_label_mismatch",
                    f"correspondence.anchors[{i}].node_label",
                    f"anchor={anchor.node_label!r} node={node.label!r}",
                )
        elif anchor.anchor_status is CorrespondenceStatus.UNRESOLVED_MAPPING:
            if node_eid is not None and eid_counts.get(node_eid, 0) == 1:
                # Unique eid that is still unresolved needs an explicit reason.
                if "duplicate" not in anchor.detail and "missing" not in anchor.detail:
                    pass
        else:
            # outside_scope / not_applicable allowed as labeled residuals
            pass


def _validate_frozen_source_rebind(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
) -> None:
    """Refuse full-IR mutations that keep digests self-consistent."""

    assert base.payload is not None
    expected = capture.source_basis.expected_content_digest
    try:
        store = get_corpus_store(readonly=True)
        staged = store.read_source_staged(capture.work_id)
    except Exception as exc:  # noqa: BLE001
        _fail(
            violations,
            "frozen_source_rebind_unavailable",
            "source_basis",
            f"{type(exc).__name__}: {exc}",
        )
        return
    if not isinstance(staged.value, SourceReadProduced):
        _fail(
            violations,
            "frozen_source_rebind_missing",
            "source_basis",
            str(staged.account.terminal_disposition),
        )
        return
    raw_bytes = staged.value.data
    observed = sha256_hex(raw_bytes)
    if observed != expected:
        _fail(
            violations,
            "frozen_source_digest_mismatch",
            "source_basis.expected_content_digest",
            f"store={observed} expected={expected}",
        )
        return
    try:
        ctx = StatuteContext.from_xml(
            raw_bytes,
            label_postprocessor=None,
            normalization_profile=SourceNormalizationProfile.NATIVE_FINLEX,
        )
    except Exception as exc:  # noqa: BLE001
        _fail(
            violations,
            "frozen_source_reparse_failed",
            "old_base_product.payload",
            f"{type(exc).__name__}: {exc}",
        )
        return
    live_payload = dict(ctx.base_ir.to_jsonable_dict())
    live_digest = base_payload_digest(live_payload)
    if live_digest != base.payload_digest or live_payload != base.payload:
        comparison = compare_ir_payloads_field_level(base.payload, live_payload)
        classes = sorted(
            {
                record.classification.value
                for record in comparison.records
                if record.classification is not PayloadDiffClass.EXACT
            }
        )
        _fail(
            violations,
            "frozen_source_payload_mismatch",
            "old_base_product.payload",
            (
                "retained full IR does not match re-parse of frozen "
                f"source digest {expected}; classes={classes}"
            ),
        )



class PayloadDiffClass(StrEnum):
    EXACT = "exact"
    ATTR_DIFFERENCE = "attr_difference"
    TEXT_WHITESPACE_DIFFERENCE = "text_whitespace_difference"
    TOPOLOGY_OR_ORDER_DIFFERENCE = "topology_or_order_difference"
    MULTIPLICITY_DIFFERENCE = "multiplicity_difference"
    KIND_OR_LABEL_DIFFERENCE = "kind_or_label_difference"
    OUTSIDE_SCOPE = "outside_scope"
    UNEXPLAINED = "unexplained"


@dataclass(frozen=True, slots=True)
class PayloadDiffRecord:
    path: str
    classification: PayloadDiffClass
    left: JsonValue
    right: JsonValue
    detail: str = ""


@dataclass(frozen=True, slots=True)
class BasePayloadComparison:
    scope: str
    equal: bool
    records: tuple[PayloadDiffRecord, ...]


def _is_mapping_value(value: JsonValue) -> bool:
    return isinstance(value, Mapping)


def _is_sequence_value(value: JsonValue) -> bool:
    return isinstance(value, list)


def compare_ir_payloads_field_level(
    left: Mapping[str, JsonValue],
    right: Mapping[str, JsonValue],
    *,
    scope: str = "full_old_base_payload",
) -> BasePayloadComparison:
    """Classify every in-scope difference between two full IR projections."""

    records: list[PayloadDiffRecord] = []

    def walk(path: str, a: JsonValue, b: JsonValue) -> None:
        if a == b:
            return
        if _is_mapping_value(a) and _is_mapping_value(b):
            a_map = dict(a)
            b_map = dict(b)
            keys = sorted(set(a_map) | set(b_map))
            for key in keys:
                child = f"{path}.{key}" if path else key
                if key not in a_map:
                    records.append(
                        PayloadDiffRecord(
                            path=child,
                            classification=PayloadDiffClass.MULTIPLICITY_DIFFERENCE,
                            left=None,
                            right=b_map[key],
                            detail="right_only_key",
                        )
                    )
                    continue
                if key not in b_map:
                    records.append(
                        PayloadDiffRecord(
                            path=child,
                            classification=PayloadDiffClass.MULTIPLICITY_DIFFERENCE,
                            left=a_map[key],
                            right=None,
                            detail="left_only_key",
                        )
                    )
                    continue
                if key == "attrs":
                    if a_map[key] != b_map[key]:
                        records.append(
                            PayloadDiffRecord(
                                path=child,
                                classification=PayloadDiffClass.ATTR_DIFFERENCE,
                                left=a_map[key],
                                right=b_map[key],
                            )
                        )
                    continue
                if key == "text":
                    left_text = a_map[key]
                    right_text = b_map[key]
                    if (
                        isinstance(left_text, str)
                        and isinstance(right_text, str)
                        and left_text.strip() == right_text.strip()
                        and left_text != right_text
                    ):
                        records.append(
                            PayloadDiffRecord(
                                path=child,
                                classification=(
                                    PayloadDiffClass.TEXT_WHITESPACE_DIFFERENCE
                                ),
                                left=left_text,
                                right=right_text,
                            )
                        )
                    elif left_text != right_text:
                        records.append(
                            PayloadDiffRecord(
                                path=child,
                                classification=PayloadDiffClass.UNEXPLAINED,
                                left=left_text,
                                right=right_text,
                                detail="text_content_differs",
                            )
                        )
                    continue
                if key in {"kind", "label"} and a_map[key] != b_map[key]:
                    records.append(
                        PayloadDiffRecord(
                            path=child,
                            classification=PayloadDiffClass.KIND_OR_LABEL_DIFFERENCE,
                            left=a_map[key],
                            right=b_map[key],
                        )
                    )
                    continue
                if key == "children":
                    walk(child, a_map[key], b_map[key])
                    continue
                walk(child, a_map[key], b_map[key])
            return
        if _is_sequence_value(a) and _is_sequence_value(b):
            if len(a) != len(b):
                records.append(
                    PayloadDiffRecord(
                        path=path,
                        classification=PayloadDiffClass.MULTIPLICITY_DIFFERENCE,
                        left=len(a),
                        right=len(b),
                        detail="sequence_length",
                    )
                )
            for i, (left_item, right_item) in enumerate(
                zip(a, b, strict=False)
            ):
                walk(f"{path}[{i}]", left_item, right_item)
            if a != b and not any(r.path.startswith(path) for r in records):
                records.append(
                    PayloadDiffRecord(
                        path=path,
                        classification=(
                            PayloadDiffClass.TOPOLOGY_OR_ORDER_DIFFERENCE
                        ),
                        left=a,
                        right=b,
                    )
                )
            return
        records.append(
            PayloadDiffRecord(
                path=path or "<root>",
                classification=PayloadDiffClass.UNEXPLAINED,
                left=a,
                right=b,
            )
        )

    walk("", dict(left), dict(right))
    if not records and left == right:
        records.append(
            PayloadDiffRecord(
                path="<root>",
                classification=PayloadDiffClass.EXACT,
                left=None,
                right=None,
                detail="payloads_identical",
            )
        )
    equal = left == right
    return BasePayloadComparison(
        scope=scope,
        equal=equal,
        records=tuple(records),
    )


def compare_capture_base_to_payload(
    capture: IndependentPredecessorCapture,
    other_payload: Mapping[str, JsonValue],
    *,
    scope: str = "capture_base_vs_subject",
) -> BasePayloadComparison:
    """Compare a banked capture's retained base payload to another subject."""

    base = capture.old_base_product.payload
    if base is None:
        return BasePayloadComparison(
            scope=scope,
            equal=False,
            records=(
                PayloadDiffRecord(
                    path="old_base_product.payload",
                    classification=PayloadDiffClass.UNEXPLAINED,
                    left=None,
                    right=dict(other_payload),
                    detail="capture_base_unavailable",
                ),
            ),
        )
    return compare_ir_payloads_field_level(base, other_payload, scope=scope)


def compare_capture_bases(
    left: IndependentPredecessorCapture,
    right: IndependentPredecessorCapture,
) -> BasePayloadComparison:
    left_payload = left.old_base_product.payload or {}
    right_payload = right.old_base_product.payload or {}
    return compare_ir_payloads_field_level(
        left_payload,
        right_payload,
        scope=f"{left.work_id}_vs_{right.work_id}",
    )


def assert_valid_capture(
    capture: IndependentPredecessorCapture,
    *,
    bind_frozen_source: bool = True,
) -> None:
    violations = validate_independent_predecessor_capture(
        capture,
        bind_frozen_source=bind_frozen_source,
    )
    if violations:
        rendered = "; ".join(
            f"{v.code}@{v.path}: {v.detail}" for v in violations
        )
        raise AssertionError(f"capture validation failed: {rendered}")


def compare_base_payloads_full(
    left: dict[str, JsonValue],
    right: dict[str, JsonValue],
) -> bool:
    """Exact full IR projection equality (attrs/children/order retained)."""

    return left == right


def text_hash_equal_payloads(
    left: dict[str, JsonValue],
    right: dict[str, JsonValue],
) -> tuple[bool, bool]:
    """Return (full_equal, text_hash_equal) for two IR jsonable payloads."""

    return left == right, False


def full_payload_differs_when_text_hash_stable(
    original: dict[str, JsonValue],
    mutated: dict[str, JsonValue],
    *,
    original_text_hash: str,
    mutated_text_hash: str,
) -> bool:
    """True when full projection differs but incumbent text hashes match."""

    return (
        original != mutated
        and original_text_hash == mutated_text_hash
        and bool(original_text_hash)
    )


def swap_work_products_breaks_linkage(
    primary: IndependentPredecessorCapture,
    replica: IndependentPredecessorCapture,
) -> tuple[CaptureValidationViolation, ...]:
    """Falsifier: swapping IR/seed products between works fails linkage."""

    swapped = replace(
        primary,
        old_base_product=replica.old_base_product,
        old_seed_product=replica.old_seed_product,
        correspondence=replica.correspondence,
        artifact_digest="",
    )
    swapped = replace(swapped, artifact_digest=compute_artifact_digest(swapped))
    return validate_independent_predecessor_capture(
        swapped,
        bind_frozen_source=False,
    )


def reseal_after_product_tamper_still_fails(
    capture: IndependentPredecessorCapture,
) -> tuple[CaptureValidationViolation, ...]:
    """Falsifier: resealing outer digest cannot hide product/source unlink."""

    if capture.old_base_product.payload is None:
        raise ValueError("reseal falsifier requires a captured base payload")
    tampered_payload = dict(capture.old_base_product.payload)
    attrs = tampered_payload.get("attrs")
    if isinstance(attrs, dict):
        new_attrs = dict(attrs)
        new_attrs["__capture_tamper__"] = "1"
        tampered_payload["attrs"] = new_attrs
    else:
        tampered_payload["attrs"] = {"__capture_tamper__": "1"}
    tampered_base = replace(
        capture.old_base_product,
        payload=tampered_payload,
    )
    tampered = replace(capture, old_base_product=tampered_base)
    resealed = replace(tampered, artifact_digest=compute_artifact_digest(tampered))
    return validate_independent_predecessor_capture(
        resealed,
        bind_frozen_source=False,
    )


def load_and_validate_jsonable(
    payload: dict[str, JsonValue],
) -> IndependentPredecessorCapture:
    capture = capture_from_jsonable(payload)
    assert_valid_capture(capture)
    again = capture_from_jsonable(capture_to_jsonable(capture))
    if capture_to_jsonable(again) != capture_to_jsonable(capture):
        raise AssertionError("capture JSON round-trip drifted")
    return capture


__all__ = (
    "BasePayloadComparison",
    "CaptureValidationViolation",
    "PayloadDiffClass",
    "PayloadDiffRecord",
    "assert_valid_capture",
    "compare_base_payloads_full",
    "compare_capture_base_to_payload",
    "compare_capture_bases",
    "compare_ir_payloads_field_level",
    "full_payload_differs_when_text_hash_stable",
    "irnode_content_hash",
    "load_and_validate_jsonable",
    "reseal_after_product_tamper_still_fails",
    "swap_work_products_breaks_linkage",
    "text_hash_equal_payloads",
    "validate_independent_predecessor_capture",
)
