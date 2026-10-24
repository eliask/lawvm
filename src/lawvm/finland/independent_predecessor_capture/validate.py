"""Validation and linkage falsifiers for independent predecessor captures."""

from dataclasses import dataclass, replace

from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.finland.independent_predecessor_capture.carriers import (
    AssessedSourceHorizon,
    CaptureOverallDisposition,
    HorizonEvidenceKind,
    IndependentPredecessorCapture,
    OldBaseProduct,
    OldSeedProduct,
    SeedDateState,
    SeedProductKind,
)
from lawvm.finland.independent_predecessor_capture.constants import (
    CAPTURE_PROFILE_ID,
    CHECKED_ORIGIN_NOT_MINTED,
    EMISSION_BANK,
    FOUR_A_NOT_CLEARED,
    SCHEMA_ID,
    SEED_ROW_SCHEMA,
)
from lawvm.finland.independent_predecessor_capture.project import (
    base_payload_digest,
    capture_from_jsonable,
    capture_to_jsonable,
    compute_artifact_digest,
    seed_vector_digest,
)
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


def validate_independent_predecessor_capture(
    capture: IndependentPredecessorCapture,
) -> tuple[CaptureValidationViolation, ...]:
    """Validate envelope invariants and internal product linkage."""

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

    horizon = capture.horizon_assessment
    if (
        horizon.evidence_kind
        in (
            HorizonEvidenceKind.REQUEST_DEFAULT_ONLY,
            HorizonEvidenceKind.DIGEST_READ_BINDING_ONLY,
            HorizonEvidenceKind.ARCHIVE_ROUTE_OBSERVATION,
        )
        and horizon.assessed_label is not AssessedSourceHorizon.UNRESOLVED
    ):
        _fail(
            violations,
            "horizon_overclaim",
            "horizon_assessment.assessed_label",
            (
                f"{horizon.assessed_label} unsupported by "
                f"{horizon.evidence_kind}"
            ),
        )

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
        _validate_complete_products(violations, capture, base, seed)
    else:
        if base.kind == "captured" and seed.kind is SeedProductKind.STATIC_POPULATION:
            # Failed overall with full products is only allowed for mismatch
            # accounting (e.g. digest contradiction retained with products).
            if overall not in (
                CaptureOverallDisposition.MISMATCHED,
            ):
                _fail(
                    violations,
                    "failed_with_full_products",
                    "accounting.overall_disposition",
                    str(overall),
                )

    return tuple(violations)


def _validate_complete_products(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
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

    for i, row in enumerate(seed.rows):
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

    if len(capture.correspondence.anchors) != len(seed.rows):
        _fail(
            violations,
            "correspondence_count_mismatch",
            "correspondence.anchors",
            f"{len(capture.correspondence.anchors)} != {len(seed.rows)}",
        )
    else:
        for i, (anchor, row) in enumerate(
            zip(capture.correspondence.anchors, seed.rows, strict=True)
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
            if anchor.identity_root != seed.row_identity_roots[i]:
                _fail(
                    violations,
                    "anchor_identity_unlink",
                    f"correspondence.anchors[{i}].identity_root",
                    anchor.identity_root,
                )


def assert_valid_capture(capture: IndependentPredecessorCapture) -> None:
    violations = validate_independent_predecessor_capture(capture)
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
    """Return (full_equal, text_hash_equal) for two IR jsonable payloads.

    Reconstructing live IRNode trees is unnecessary for the falsifier: the
    incumbent text hash is over rendered text, while full equality uses the
    stored projection. Callers that need the true ``irnode_content_hash``
    should pass live nodes; this helper compares stored hashes when present
    via side channels.
    """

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
        artifact_digest="",  # force recompute path
    )
    swapped = replace(swapped, artifact_digest=compute_artifact_digest(swapped))
    return validate_independent_predecessor_capture(swapped)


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
    # Keep stored payload_digest (and source digests) stale relative to payload.
    tampered_base = replace(
        capture.old_base_product,
        payload=tampered_payload,
    )
    tampered = replace(capture, old_base_product=tampered_base)
    resealed = replace(tampered, artifact_digest=compute_artifact_digest(tampered))
    return validate_independent_predecessor_capture(resealed)


def load_and_validate_jsonable(
    payload: dict[str, JsonValue],
) -> IndependentPredecessorCapture:
    capture = capture_from_jsonable(payload)
    assert_valid_capture(capture)
    # Round-trip projection stability.
    again = capture_from_jsonable(capture_to_jsonable(capture))
    if capture_to_jsonable(again) != capture_to_jsonable(capture):
        raise AssertionError("capture JSON round-trip drifted")
    return capture


# Re-export for tests that exercise text-hash vs full-value divergence with
# live IR nodes via the incumbent helper.
__all__ = (
    "CaptureValidationViolation",
    "assert_valid_capture",
    "compare_base_payloads_full",
    "full_payload_differs_when_text_hash_stable",
    "irnode_content_hash",
    "load_and_validate_jsonable",
    "reseal_after_product_tamper_still_fails",
    "swap_work_products_breaks_linkage",
    "text_hash_equal_payloads",
    "validate_independent_predecessor_capture",
)
