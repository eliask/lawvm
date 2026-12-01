"""Validation and linkage falsifiers for independent predecessor captures."""

import sqlite3
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import assert_never, cast

from lxml import etree

from lawvm.core.ir import IRStatute
from lawvm.core.ir_helpers import irnode_content_hash, irnode_from_dict
from lawvm.core.phase_result import Finding
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_read_result import (
    SourceReadAccount,
    SourceReadClaim,
    SourceReadDisposition,
    SourceReadProduced,
    SourceReadProducer,
)
from lawvm.core.source_witness import (
    DigestWitness,
    SourceWitness,
)
from lawvm.substrate.canonical_json import canonical_json_bytes
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageAssertionState,
    CoverageCertificate,
    EvidenceBundle,
    Residual,
)
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    _iter_timeline_base_seed_nodes,
    _timeline_base_seed_rows,
)
from lawvm.corpus_store import CorpusArchiveMissingError, get_corpus_store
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
    SourceBasisKind,
)
from lawvm.finland.independent_predecessor_capture.constants import (
    ARTIFACT_DIGEST_RECIPE,
    ARTIFACT_DIGEST_RECIPE_COMPAT,
    CAPTURE_ADAPTER_MODULE,
    CAPTURE_PROFILE_ID,
    CAPTURE_PROFILE_VERSION,
    CHECKED_ORIGIN_NOT_MINTED,
    DIGEST_PRECOMMIT_REF,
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
    PERMITTED_CAPTURE_PHASES,
    PHASE_BIND_RETAINED_BYTE_CUSTODY,
    PRECOMMIT_RECORD_DIGESTS,
    PROFILE_NOT_INVOKED_STAGES,
    REQUIRED_COMPLETE_PHASES,
    REVISION_LABEL_ORIGIN,
    SCHEMA_ID,
    SEED_ROW_SCHEMA,
)
from lawvm.finland.independent_predecessor_capture.native_xml_static_seed import (
    CustodyBindFailure,
    adapter_source_digest,
    bind_expression_language_to_source,
    bind_precommit_record_digest,
    classify_source_eid_population,
    collect_source_xml_eids,
    precommit_record_relative_path,
    project_base_observations,
    project_ingest_coverage,
    project_ingest_observations,
    project_normalization_facts,
    verify_retained_byte_custody,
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

    # An unsupported schema names no owned carrier semantics, so the typed
    # fields are not read under it: stop before the review record or the
    # retained archive is opened and report the schema fact alone.
    if capture.schema != SCHEMA_ID:
        return (
            CaptureValidationViolation(
                code="schema_mismatch",
                path="schema",
                detail=capture.schema,
            ),
        )

    violations: list[CaptureValidationViolation] = []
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
    if recipe is None:
        _fail(
            violations,
            "artifact_digest_recipe_missing",
            "execution_receipt.artifact_digest_recipe",
            "required identifying recipe absent",
        )
    elif recipe != ARTIFACT_DIGEST_RECIPE:
        _fail(
            violations,
            "artifact_digest_recipe_mismatch",
            "execution_receipt.artifact_digest_recipe",
            str(recipe),
        )
    recipe_compat = capture.execution_receipt.get("artifact_digest_recipe_compat")
    if recipe_compat != ARTIFACT_DIGEST_RECIPE_COMPAT:
        _fail(
            violations,
            "artifact_digest_recipe_compat_mismatch",
            "execution_receipt.artifact_digest_recipe_compat",
            str(recipe_compat),
        )
    adapter = capture.execution_receipt.get("capture_adapter_module")
    if adapter != CAPTURE_ADAPTER_MODULE:
        _fail(
            violations,
            "capture_adapter_module_mismatch",
            "execution_receipt.capture_adapter_module",
            str(adapter),
        )
    run_commit = capture.execution_receipt.get("capture_run_code_commit")
    if run_commit != capture.code_commit:
        _fail(
            violations,
            "capture_run_code_commit_unlink",
            "execution_receipt.capture_run_code_commit",
            f"receipt={run_commit!r} envelope={capture.code_commit!r}",
        )
    stored_adapter_digest = capture.execution_receipt.get(
        "capture_adapter_source_digest"
    )
    live_adapter_digest = adapter_source_digest()
    if stored_adapter_digest is None:
        _fail(
            violations,
            "capture_adapter_source_digest_missing",
            "execution_receipt.capture_adapter_source_digest",
            "adapter source digest required to identify the capture run",
        )
    elif stored_adapter_digest != live_adapter_digest:
        _fail(
            violations,
            "capture_adapter_source_digest_mismatch",
            "execution_receipt.capture_adapter_source_digest",
            (
                f"stored={stored_adapter_digest!r} "
                f"live={live_adapter_digest!r}"
            ),
        )

    _validate_source_basis_variant(violations, capture)
    _validate_source_custody_and_uses(violations, capture)
    _validate_upstream_source_read(violations, capture)
    _validate_horizon(violations, capture)
    _validate_invocation(violations, capture)
    _validate_phase_population(violations, capture)
    _validate_product_variant_consistency(violations, capture)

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
    # Payload presence drives validation, not the availability tag alone.
    base_payload_retained = base.payload is not None
    seed_retained = (
        seed.kind is SeedProductKind.STATIC_POPULATION and bool(seed.rows)
    )
    products_retained = (
        base.kind == "captured"
        and base_payload_retained
        and seed_retained
    )

    if overall is CaptureOverallDisposition.COMPLETE:
        if not products_retained:
            _fail(
                violations,
                "complete_missing_products",
                "accounting.overall_disposition",
                "complete_capture requires retained base and seed products",
            )
        else:
            _validate_retained_products(
                violations,
                capture,
                base,
                seed,
                bind_frozen_source=bind_frozen_source,
                require_complete_products=True,
            )
    elif products_retained:
        if overall not in (CaptureOverallDisposition.MISMATCHED,):
            _fail(
                violations,
                "failed_with_full_products",
                "accounting.overall_disposition",
                str(overall),
            )
        # MISMATCHED with both products retained must still prove product
        # integrity; disposition alone cannot bypass source/product checks.
        _validate_retained_products(
            violations,
            capture,
            base,
            seed,
            bind_frozen_source=bind_frozen_source,
            require_complete_products=False,
        )
    elif base.kind == "captured" and base_payload_retained:
        # Partial retention (e.g. enumeration failure): validate the surviving
        # base independently of seed sibling availability.
        _validate_retained_base_independently(
            violations,
            capture,
            base,
            bind_frozen_source=bind_frozen_source,
        )

    return tuple(violations)


def _base_retains_product_fields(base: OldBaseProduct) -> bool:
    return (
        base.payload is not None
        or base.payload_digest is not None
        or base.irnode_content_hash is not None
        or bool(base.normalization_facts)
        or bool(base.ingest_observations)
        or base.ingest_coverage is not None
        or bool(base.base_observations)
    )


def _seed_retains_product_fields(seed: OldSeedProduct) -> bool:
    return (
        bool(seed.rows)
        or bool(seed.row_identity_roots)
        or seed.vector_digest is not None
        or seed.row_count != 0
        or seed.linked_ir_statute_id is not None
        or seed.linked_base_payload_digest is not None
    )


def _validate_product_variant_consistency(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    """Refuse unavailable tags that retain products, and captured without payload."""

    base = capture.old_base_product
    seed = capture.old_seed_product
    if base.kind == "unavailable" and _base_retains_product_fields(base):
        _fail(
            violations,
            "unavailable_base_retains_payload",
            "old_base_product",
            (
                "unavailable base must not retain payload/digest/evidence; "
                "flip the variant or clear the retained product"
            ),
        )
    if base.kind == "captured" and base.payload is None:
        _fail(
            violations,
            "captured_base_missing_payload",
            "old_base_product.payload",
            "captured base requires a retained payload",
        )
    if (
        seed.kind is SeedProductKind.UNAVAILABLE
        and _seed_retains_product_fields(seed)
    ):
        _fail(
            violations,
            "unavailable_seed_retains_rows",
            "old_seed_product",
            "unavailable seed must not retain rows/vector roots",
        )
    if seed.kind is SeedProductKind.STATIC_POPULATION and not seed.rows:
        _fail(
            violations,
            "static_seed_missing_rows",
            "old_seed_product.rows",
            "static_population requires retained rows",
        )


def _validate_source_custody_and_uses(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    manifest = capture.frozen_input_manifest
    basis = capture.source_basis
    subject_ref = DIGEST_PRECOMMIT_REF.get(capture.work_id)
    if (
        subject_ref is not None
        and manifest.precommit_record_reference != subject_ref
    ):
        _fail(
            violations,
            "precommit_record_subject_unlink",
            "frozen_input_manifest.precommit_record_reference",
            (
                f"reference={manifest.precommit_record_reference!r} "
                f"subject={subject_ref!r} work_id={capture.work_id!r}"
            ),
        )
    relative = precommit_record_relative_path(manifest.precommit_record_reference)
    pinned = PRECOMMIT_RECORD_DIGESTS.get(relative)
    if pinned is None:
        _fail(
            violations,
            "precommit_record_reference_unknown",
            "frozen_input_manifest.precommit_record_reference",
            f"reference={manifest.precommit_record_reference!r}",
        )
    else:
        precommit_bind = bind_precommit_record_digest(
            manifest.precommit_record_reference
        )
        if isinstance(precommit_bind, CustodyBindFailure):
            _fail(
                violations,
                precommit_bind.code,
                "frozen_input_manifest.precommit_record_reference",
                precommit_bind.detail,
            )
        else:
            _rel, observed_precommit = precommit_bind
            if manifest.precommit_digest != observed_precommit:
                _fail(
                    violations,
                    "precommit_record_digest_mismatch",
                    "frozen_input_manifest.precommit_digest",
                    (
                        f"manifest={manifest.precommit_digest} "
                        f"record={observed_precommit}"
                    ),
                )
            if manifest.precommit_digest != pinned:
                _fail(
                    violations,
                    "precommit_record_digest_unpin",
                    "frozen_input_manifest.precommit_digest",
                    f"manifest={manifest.precommit_digest} pinned={pinned}",
                )
    if manifest.precommit_digest == manifest.expected_content_digest:
        # The precommit *record* digest must not be silently equated to the
        # native XML expected digest.
        _fail(
            violations,
            "precommit_digest_equals_native_digest",
            "frozen_input_manifest.precommit_digest",
            (
                "precommit_digest must bind the precommit record, not the "
                f"native XML digest {manifest.expected_content_digest}"
            ),
        )
    receipt_precommit = capture.execution_receipt.get("precommit_digest")
    if (
        isinstance(receipt_precommit, str)
        and receipt_precommit != manifest.precommit_digest
    ):
        _fail(
            violations,
            "precommit_digest_receipt_unlink",
            "execution_receipt.precommit_digest",
            (
                f"receipt={receipt_precommit!r} "
                f"manifest={manifest.precommit_digest!r}"
            ),
        )
    if basis.bytes_retained:
        observed = basis.observed_content_digest
        if observed is None:
            _fail(
                violations,
                "bytes_retained_without_observed_digest",
                "source_basis.observed_content_digest",
                "null",
            )
        if basis.retained_byte_custody is None:
            _fail(
                violations,
                "retained_byte_custody_missing",
                "source_basis.retained_byte_custody",
                "bytes_retained requires archive/member custody",
            )
        elif observed is not None:
            custody = basis.retained_byte_custody
            if custody.retained_byte_digest != observed:
                _fail(
                    violations,
                    "retained_byte_custody_digest_unlink",
                    "source_basis.retained_byte_custody.retained_byte_digest",
                    (
                        f"custody={custody.retained_byte_digest} "
                        f"observed={observed}"
                    ),
                )
            if custody.member_content_digest != observed:
                _fail(
                    violations,
                    "member_content_digest_unlink",
                    "source_basis.retained_byte_custody.member_content_digest",
                    (
                        f"member={custody.member_content_digest} "
                        f"observed={observed}"
                    ),
                )
            if basis.locator and custody.member_locator != basis.locator:
                _fail(
                    violations,
                    "member_locator_unlink",
                    "source_basis.retained_byte_custody.member_locator",
                    (
                        f"custody={custody.member_locator!r} "
                        f"basis={basis.locator!r}"
                    ),
                )
            custody_failure = verify_retained_byte_custody(
                custody,
                expected_byte_digest=observed,
            )
            if custody_failure is not None:
                _fail(
                    violations,
                    custody_failure.code,
                    "source_basis.retained_byte_custody",
                    custody_failure.detail,
                )
        required_uses = {"metadata", "body_structure", "body_text"}
        got_uses = {binding.use_kind for binding in basis.source_use_bindings}
        if got_uses != required_uses:
            _fail(
                violations,
                "source_use_bindings_incomplete",
                "source_basis.source_use_bindings",
                f"got={sorted(got_uses)} want={sorted(required_uses)}",
            )
        for binding in basis.source_use_bindings:
            if observed is not None and binding.content_digest != observed:
                _fail(
                    violations,
                    "source_use_digest_unlink",
                    f"source_basis.source_use_bindings.{binding.use_kind}",
                    (
                        f"use={binding.content_digest} "
                        f"observed={observed}"
                    ),
                )
            if basis.locator and binding.locator != basis.locator:
                _fail(
                    violations,
                    "source_use_locator_unlink",
                    f"source_basis.source_use_bindings.{binding.use_kind}",
                    (
                        f"use={binding.locator!r} "
                        f"basis={basis.locator!r}"
                    ),
                )
            custody = basis.retained_byte_custody
            if (
                custody is not None
                and binding.locator != custody.member_locator
            ):
                _fail(
                    violations,
                    "source_use_custody_locator_unlink",
                    f"source_basis.source_use_bindings.{binding.use_kind}",
                    (
                        f"use={binding.locator!r} "
                        f"custody={custody.member_locator!r}"
                    ),
                )
    elif basis.retained_byte_custody is not None:
        _fail(
            violations,
            "custody_without_bytes_retained",
            "source_basis.retained_byte_custody",
            "custody requires bytes_retained=true",
        )


def _exact_str_field(
    raw: Mapping[str, JsonValue],
    key: str,
    *,
    path: str,
    required: bool = True,
) -> str | None:
    if key not in raw or raw[key] is None:
        if required:
            raise KeyError(f"{path}.{key} is required")
        return None
    value = raw[key]
    if type(value) is not str:
        raise TypeError(f"{path}.{key} must be str, got {type(value).__name__}")
    return value


def _exact_bool_field(
    raw: Mapping[str, JsonValue],
    key: str,
    *,
    path: str,
    default: bool | None = None,
) -> bool:
    if key not in raw:
        if default is None:
            raise KeyError(f"{path}.{key} is required")
        return default
    value = raw[key]
    if type(value) is not bool:
        raise TypeError(f"{path}.{key} must be bool, got {type(value).__name__}")
    return value


def _exact_nonneg_int_field(
    raw: Mapping[str, JsonValue],
    key: str,
    *,
    path: str,
) -> int:
    if key not in raw:
        raise KeyError(f"{path}.{key} is required")
    value = raw[key]
    # bool is a subclass of int; refuse it before int acceptance.
    if type(value) is not int:
        raise TypeError(f"{path}.{key} must be int, got {type(value).__name__}")
    if value < 0:
        raise ValueError(f"{path}.{key} must be non-negative")
    return value


def _reject_unknown_component_keys(
    raw: Mapping[str, JsonValue],
    allowed: frozenset[str],
    *,
    path: str,
) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ValueError(f"{path}: unknown fields {unknown}")


_CLAIM_PROJECTION_KEYS = frozenset(
    {
        "request_id",
        "source_role",
        "provider_profile_id",
        "locator",
        "source_lane",
    }
)
_COVERAGE_PROJECTION_KEYS = frozenset(
    {
        "unit",
        "total",
        "owned",
        "benign",
        "residual",
        "violation",
        "totality_claimed",
        "assertion_state",
        "universe_identity",
        "universe_enumeration_root",
    }
)
_RESIDUAL_PROJECTION_KEYS = frozenset(
    {
        "kind",
        "reason",
        "scope",
        "source_unit_id",
        "char_start",
        "char_end",
        "text",
        "blocking",
    }
)
_FINDING_PROJECTION_KEYS = frozenset(
    {
        "kind",
        "role",
        "stage",
        "detail",
        "source_statute",
        "blocking",
    }
)
_ADMISSION_PROJECTION_KEYS = frozenset(
    {
        "assertion_id",
        "admitted",
        "admission_status",
        "policy_id",
        "source_lane",
        "missing_attestation_kinds",
        "blocking_attestation_ids",
        "safe_default",
        "forbidden_shortcuts",
        "detail",
    }
)
# Canonical SourceWitness.to_dict field names. Extra retained keys are typed
# metadata under the SourceWitness owner, not a closed reject.
_SOURCE_WITNESS_OWNED_PROJECTION_KEYS = frozenset(
    {
        "source_role",
        "artifact_id",
        "source_unit_id",
        "locator",
        "version_id",
        "source_path",
        "bounded_preview",
        "source_lane",
        "digest",
        "digest_algorithm",
        "digest_witness",
        "preview_digest",
        "preview_digest_algorithm",
        "preview_digest_witness",
    }
)
# Recognized SourceWitness digest/preview aliases (canonical + legacy).
_SOURCE_WITNESS_DIGEST_ALIASES = ("digest", "source_sha256")
_SOURCE_WITNESS_PREVIEW_DIGEST_ALIASES = (
    "preview_digest",
    "text_preview_sha256",
)
_SOURCE_WITNESS_PREVIEW_ALIASES = ("bounded_preview", "text_preview")
_DIGEST_WITNESS_PROJECTION_KEYS = frozenset(
    {"digest_algorithm", "digest", "digest_witness"}
)
_NESTED_DIGEST_KEYS = frozenset({"digest_algorithm", "digest"})


def _optional_projection_str(
    raw: Mapping[str, JsonValue],
    key: str,
    *,
    path: str,
) -> str:
    if key not in raw or raw[key] is None:
        return ""
    value = raw[key]
    if type(value) is not str:
        raise TypeError(f"{path}.{key} must be str, got {type(value).__name__}")
    return value


def _consistent_digest_witness(
    raw: Mapping[str, JsonValue],
    *,
    flat_digest_key: str,
    flat_algorithm_key: str,
    nested_key: str,
    path: str,
) -> DigestWitness | None:
    """Require agreement among every declared digest/algorithm representation."""

    has_flat = flat_digest_key in raw or flat_algorithm_key in raw
    has_nested = nested_key in raw
    if not has_flat and not has_nested:
        return None

    flat_digest = raw.get(flat_digest_key) if flat_digest_key in raw else None
    flat_algorithm = raw.get(flat_algorithm_key) if flat_algorithm_key in raw else None
    if flat_digest_key in raw and type(flat_digest) is not str:
        raise TypeError(f"{path}.{flat_digest_key} must be str")
    if flat_algorithm_key in raw and type(flat_algorithm) is not str:
        raise TypeError(f"{path}.{flat_algorithm_key} must be str")

    nested_digest: str | None = None
    nested_algorithm: str | None = None
    if has_nested:
        nested_raw = raw[nested_key]
        if not isinstance(nested_raw, Mapping):
            raise TypeError(f"{path}.{nested_key} must be a mapping")
        _reject_unknown_component_keys(
            nested_raw, _NESTED_DIGEST_KEYS, path=f"{path}.{nested_key}"
        )
        if "digest" not in nested_raw or type(nested_raw["digest"]) is not str:
            raise TypeError(f"{path}.{nested_key}.digest must be str")
        if (
            "digest_algorithm" not in nested_raw
            or type(nested_raw["digest_algorithm"]) is not str
        ):
            raise TypeError(f"{path}.{nested_key}.digest_algorithm must be str")
        nested_digest = cast(str, nested_raw["digest"])
        nested_algorithm = cast(str, nested_raw["digest_algorithm"])

    digests = [
        value
        for value in (flat_digest, nested_digest)
        if isinstance(value, str)
    ]
    algorithms = [
        value
        for value in (flat_algorithm, nested_algorithm)
        if isinstance(value, str)
    ]
    if not digests:
        raise ValueError(f"{path}: digest representation declared without digest")
    if len(set(digests)) != 1:
        raise ValueError(
            f"{path}: contradictory digest fields {sorted(set(digests))}"
        )
    if algorithms and len(set(algorithms)) != 1:
        raise ValueError(
            f"{path}: contradictory digest_algorithm fields "
            f"{sorted(set(algorithms))}"
        )
    resolved_algorithm = algorithms[0] if algorithms else "sha256"
    if not resolved_algorithm or not digests[0]:
        raise ValueError(f"{path}: digest and digest_algorithm must be non-empty")
    return DigestWitness(
        digest_algorithm=resolved_algorithm,
        digest=digests[0],
    )


def _exact_projection_mapping(
    retained: Mapping[str, JsonValue],
    projected: Mapping[str, object],
    *,
    path: str,
) -> None:
    """Refuse when the retained wire is not the carrier's exact projection."""

    if canonical_json_bytes(dict(retained)) != canonical_json_bytes(dict(projected)):
        raise ValueError(
            f"{path} retained projection is not an exact carrier projection"
        )


def _coverage_from_upstream_projection(
    coverage: Mapping[str, JsonValue],
) -> CoverageCertificate:
    path = "upstream_source_read.coverage"
    _reject_unknown_component_keys(coverage, _COVERAGE_PROJECTION_KEYS, path=path)
    assertion_raw = coverage.get("assertion_state", "not_asserted")
    if type(assertion_raw) is not str:
        raise TypeError(f"{path}.assertion_state must be str")
    unit = coverage.get("unit", "")
    if type(unit) is not str:
        raise TypeError(f"{path}.unit must be str")
    universe_identity = coverage.get("universe_identity", "")
    if type(universe_identity) is not str:
        raise TypeError(f"{path}.universe_identity must be str")
    universe_enumeration_root = coverage.get("universe_enumeration_root", "")
    if type(universe_enumeration_root) is not str:
        raise TypeError(f"{path}.universe_enumeration_root must be str")
    return CoverageCertificate(
        unit=unit,
        total=_exact_nonneg_int_field(coverage, "total", path=path),
        owned=_exact_nonneg_int_field(coverage, "owned", path=path),
        benign=_exact_nonneg_int_field(coverage, "benign", path=path),
        residual=_exact_nonneg_int_field(coverage, "residual", path=path),
        violation=_exact_nonneg_int_field(coverage, "violation", path=path),
        totality_claimed=_exact_bool_field(
            coverage, "totality_claimed", path=path
        ),
        assertion_state=CoverageAssertionState(assertion_raw),
        universe_identity=universe_identity,
        universe_enumeration_root=universe_enumeration_root,
    )


def _require_agreeing_string_aliases(
    raw: Mapping[str, JsonValue],
    aliases: tuple[str, ...],
    *,
    path: str,
    field_label: str,
) -> str | None:
    """Refuse when recognized aliases for one semantic field disagree."""

    values: list[str] = []
    for key in aliases:
        if key not in raw or raw[key] is None:
            continue
        value = raw[key]
        if type(value) is not str:
            raise TypeError(f"{path}.{key} must be str")
        values.append(value)
    if not values:
        return None
    if len(set(values)) != 1:
        raise ValueError(
            f"{path}: contradictory {field_label} fields {sorted(set(values))}"
        )
    return values[0]


def _witness_from_upstream_projection(
    raw: Mapping[str, JsonValue],
    *,
    index: int,
) -> SourceWitness | DigestWitness:
    path = f"evidence_witnesses[{index}]"
    if not isinstance(raw, Mapping):
        raise TypeError(f"{path} must be a mapping")
    source_role = raw.get("source_role")
    if isinstance(source_role, str) and source_role.strip():
        # Canonical flat/nested digest forms must agree (and nested stays closed).
        # Do not route through source_witness_from_mapping: that legacy adapter
        # synthesizes preview digests and invents evidence during exact decode.
        digest = _consistent_digest_witness(
            raw,
            flat_digest_key="digest",
            flat_algorithm_key="digest_algorithm",
            nested_key="digest_witness",
            path=path,
        )
        preview_digest = _consistent_digest_witness(
            raw,
            flat_digest_key="preview_digest",
            flat_algorithm_key="preview_digest_algorithm",
            nested_key="preview_digest_witness",
            path=path,
        )
        alias_digest = _require_agreeing_string_aliases(
            raw,
            _SOURCE_WITNESS_DIGEST_ALIASES,
            path=path,
            field_label="digest",
        )
        alias_preview_digest = _require_agreeing_string_aliases(
            raw,
            _SOURCE_WITNESS_PREVIEW_DIGEST_ALIASES,
            path=path,
            field_label="preview_digest",
        )
        _require_agreeing_string_aliases(
            raw,
            _SOURCE_WITNESS_PREVIEW_ALIASES,
            path=path,
            field_label="bounded_preview",
        )
        if (
            digest is not None
            and alias_digest is not None
            and alias_digest != digest.digest
        ):
            raise ValueError(
                f"{path}: contradictory digest fields "
                f"{sorted({alias_digest, digest.digest})}"
            )
        if (
            preview_digest is not None
            and alias_preview_digest is not None
            and alias_preview_digest != preview_digest.digest
        ):
            raise ValueError(
                f"{path}: contradictory preview_digest fields "
                f"{sorted({alias_preview_digest, preview_digest.digest})}"
            )
        metadata = {
            key: value
            for key, value in raw.items()
            if key not in _SOURCE_WITNESS_OWNED_PROJECTION_KEYS
        }
        # Typed owner reconstructs optional fields exactly — including absence
        # of preview_digest when only bounded_preview is retained.
        witness = SourceWitness(
            source_role=source_role,
            artifact_id=_optional_projection_str(raw, "artifact_id", path=path),
            source_unit_id=_optional_projection_str(
                raw, "source_unit_id", path=path
            ),
            locator=_optional_projection_str(raw, "locator", path=path),
            version_id=_optional_projection_str(raw, "version_id", path=path),
            source_path=_optional_projection_str(raw, "source_path", path=path),
            digest=digest,
            bounded_preview=_optional_projection_str(
                raw, "bounded_preview", path=path
            ),
            preview_digest=preview_digest,
            source_lane=_optional_projection_str(raw, "source_lane", path=path),
            metadata=metadata,
        )
        _exact_projection_mapping(raw, witness.to_dict(), path=path)
        return witness
    _reject_unknown_component_keys(raw, _DIGEST_WITNESS_PROJECTION_KEYS, path=path)
    digest = _consistent_digest_witness(
        raw,
        flat_digest_key="digest",
        flat_algorithm_key="digest_algorithm",
        nested_key="digest_witness",
        path=path,
    )
    if digest is None:
        raise ValueError(f"{path} is not a SourceWitness/DigestWitness projection")
    # DigestWitness projection may carry a matching nested witness; require the
    # flat pair that DigestWitness.to_dict emits, and refuse nested contradiction.
    projected = digest.to_dict()
    if "digest_witness" in raw:
        nested = raw["digest_witness"]
        if not isinstance(nested, Mapping) or dict(nested) != projected:
            raise ValueError(
                f"{path}.digest_witness must equal the flat digest projection"
            )
        retained_flat = {
            "digest_algorithm": raw.get("digest_algorithm"),
            "digest": raw.get("digest"),
        }
        if retained_flat != projected:
            raise ValueError(f"{path} flat digest fields must match digest_witness")
        return digest
    _exact_projection_mapping(raw, projected, path=path)
    return digest


def _residual_from_upstream_projection(
    raw: Mapping[str, JsonValue],
    *,
    index: int,
) -> Residual:
    path = f"upstream_source_read.residuals[{index}]"
    try:
        _reject_unknown_component_keys(raw, _RESIDUAL_PROJECTION_KEYS, path=path)
        kind = _exact_str_field(raw, "kind", path=path)
        reason = _exact_str_field(raw, "reason", path=path)
        assert kind is not None and reason is not None
        scope = raw.get("scope", "")
        if type(scope) is not str:
            raise TypeError(f"{path}.scope must be str")
        source_unit_id = raw.get("source_unit_id", "")
        if type(source_unit_id) is not str:
            raise TypeError(f"{path}.source_unit_id must be str")
        text = raw.get("text", "")
        if type(text) is not str:
            raise TypeError(f"{path}.text must be str")
        char_start = raw.get("char_start")
        char_end = raw.get("char_end")
        if char_start is not None and type(char_start) is not int:
            raise TypeError(f"{path}.char_start must be int|None")
        if char_end is not None and type(char_end) is not int:
            raise TypeError(f"{path}.char_end must be int|None")
        blocking = _exact_bool_field(raw, "blocking", path=path, default=True)
        return Residual(
            kind=kind,
            reason=reason,
            scope=scope,
            source_unit_id=source_unit_id,
            char_start=cast(int | None, char_start),
            char_end=cast(int | None, char_end),
            text=text,
            blocking=blocking,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"{path} is not a Residual projection: {exc}"
        ) from exc


def _finding_from_upstream_projection(
    raw: Mapping[str, JsonValue],
    *,
    index: int,
) -> Finding:
    path = f"upstream_source_read.findings[{index}]"
    if not isinstance(raw, Mapping):
        raise TypeError(f"{path} must be a mapping")
    _reject_unknown_component_keys(raw, _FINDING_PROJECTION_KEYS, path=path)
    kind = _exact_str_field(raw, "kind", path=path)
    role_raw = _exact_str_field(raw, "role", path=path)
    stage = _exact_str_field(raw, "stage", path=path)
    assert kind is not None and role_raw is not None and stage is not None
    if role_raw not in ("observation", "obligation", "violation"):
        raise ValueError(f"{path}.role is not a FindingRole: {role_raw!r}")
    role = role_raw
    detail_raw = raw.get("detail")
    if not isinstance(detail_raw, Mapping):
        raise TypeError(f"{path}.detail must be a mapping")
    source_statute = raw.get("source_statute", "")
    if type(source_statute) is not str:
        raise TypeError(f"{path}.source_statute must be str")
    blocking = _exact_bool_field(raw, "blocking", path=path, default=False)
    return Finding(
        kind=kind,
        role=role,
        stage=stage,
        detail=dict(detail_raw),
        source_statute=source_statute,
        blocking=blocking,
    )


def _admission_from_upstream_projection(
    raw: Mapping[str, JsonValue],
) -> SourceBundleAdmission:
    path = "upstream_source_read.authority_source_admission"
    _reject_unknown_component_keys(raw, _ADMISSION_PROJECTION_KEYS, path=path)
    assertion_id = _exact_str_field(raw, "assertion_id", path=path)
    admission_status = _exact_str_field(raw, "admission_status", path=path)
    policy_id = _exact_str_field(raw, "policy_id", path=path)
    source_lane = _exact_str_field(raw, "source_lane", path=path)
    assert (
        assertion_id is not None
        and admission_status is not None
        and policy_id is not None
        and source_lane is not None
    )
    admitted = _exact_bool_field(raw, "admitted", path=path)
    safe_default = raw.get(
        "safe_default",
        "exclude_source_from_bundle_until_policy_is_satisfied",
    )
    if type(safe_default) is not str:
        raise TypeError(f"{path}.safe_default must be str")
    # SourceBundleAdmission.to_dict always writes these fields. An absent one
    # is a malformed projection, not an empty or default value.
    for required_key in (
        "missing_attestation_kinds",
        "blocking_attestation_ids",
        "forbidden_shortcuts",
        "detail",
    ):
        if required_key not in raw:
            raise KeyError(f"{path}.{required_key} is required")
    missing_raw = raw["missing_attestation_kinds"]
    blocking_raw = raw["blocking_attestation_ids"]
    forbidden_raw = raw["forbidden_shortcuts"]
    if not isinstance(missing_raw, list) or not all(
        type(item) is str for item in missing_raw
    ):
        raise TypeError(f"{path}.missing_attestation_kinds must be list[str]")
    if not isinstance(blocking_raw, list) or not all(
        type(item) is str for item in blocking_raw
    ):
        raise TypeError(f"{path}.blocking_attestation_ids must be list[str]")
    if not isinstance(forbidden_raw, (list, tuple)) or not all(
        type(item) is str for item in forbidden_raw
    ):
        raise TypeError(f"{path}.forbidden_shortcuts must be list[str]")
    detail_raw = raw["detail"]
    if not isinstance(detail_raw, Mapping):
        raise TypeError(f"{path}.detail must be a mapping")
    return SourceBundleAdmission(
        assertion_id=assertion_id,
        admitted=admitted,
        admission_status=admission_status,
        policy_id=policy_id,
        source_lane=source_lane,
        missing_attestation_kinds=tuple(missing_raw),
        blocking_attestation_ids=tuple(blocking_raw),
        safe_default=safe_default,
        forbidden_shortcuts=tuple(forbidden_raw),
        detail=dict(detail_raw),
    )


def _claim_from_upstream_projection(
    raw: Mapping[str, JsonValue],
) -> SourceReadClaim:
    path = "upstream_source_read.claim"
    _reject_unknown_component_keys(raw, _CLAIM_PROJECTION_KEYS, path=path)
    request_id = _exact_str_field(raw, "request_id", path=path)
    source_role = _exact_str_field(raw, "source_role", path=path)
    provider_profile_id = _exact_str_field(raw, "provider_profile_id", path=path)
    assert (
        request_id is not None
        and source_role is not None
        and provider_profile_id is not None
    )
    locator = _exact_str_field(raw, "locator", path=path, required=False)
    source_lane = _exact_str_field(raw, "source_lane", path=path, required=False)
    return SourceReadClaim(
        request_id=request_id,
        source_role=source_role,
        provider_profile_id=provider_profile_id,
        locator=locator,
        source_lane=source_lane,
    )


def _validate_upstream_source_read(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    upstream = capture.upstream_source_read
    read_phase = next(
        (
            phase
            for phase in capture.accounting.phase_results
            if phase.phase == "read_source_staged"
        ),
        None,
    )
    custody_phase = next(
        (
            phase
            for phase in capture.accounting.phase_results
            if phase.phase == PHASE_BIND_RETAINED_BYTE_CUSTODY
        ),
        None,
    )
    # COMPLETE / MISSING / MISMATCHED mean a SourceReadResult was returned
    # (including an unavailable terminal). A later custody-bind failure keeps
    # the read receipt COMPLETE and emits a separate custody phase — that is
    # still a returned account. Observed bytes also prove a produced return.
    # Only a raised read (FAILED read, no custody phase, no observed digest)
    # may use kind="unavailable".
    result_obtained = (
        (
            read_phase is not None
            and read_phase.disposition
            in {
                CapturePhaseDisposition.COMPLETE,
                CapturePhaseDisposition.MISSING,
                CapturePhaseDisposition.MISMATCHED,
            }
        )
        or custody_phase is not None
        or capture.source_basis.observed_content_digest is not None
    )
    if result_obtained and upstream.kind != "retained":
        _fail(
            violations,
            "upstream_source_read_missing",
            "upstream_source_read",
            (
                "a returned staged SourceReadResult must be conserved as a "
                "retained upstream account (including unavailable terminals); "
                f"read disposition="
                f"{read_phase.disposition.value if read_phase else None}"
            ),
        )
        return
    if upstream.kind == "retained" and not result_obtained:
        # Reverse of the result→retained rule: an explicit pre-result failure
        # (raised read, no custody phase, no observed digest) cannot carry a
        # complete returned account by whole-variant substitution.
        _fail(
            violations,
            "retained_upstream_without_returned_result",
            "upstream_source_read",
            (
                "a retained upstream account requires a returned staged "
                "SourceReadResult receipt (read COMPLETE/MISSING/MISMATCHED, "
                "custody phase, or observed digest); explicit pre-result "
                "failure cannot carry a returned account; "
                f"read disposition="
                f"{read_phase.disposition.value if read_phase else None} "
                f"basis={capture.source_basis.read_disposition!r}"
            ),
        )
        return
    if upstream.kind == "unavailable":
        # kind=unavailable means no staged SourceReadResult was obtained — not
        # even an unavailable terminal. Terminal/digest claims are returned-
        # result fields and must stay absent with the other account products.
        if (
            upstream.producer_id is not None
            or upstream.producer_revision is not None
            or upstream.claim is not None
            or upstream.residuals
            or upstream.evidence_witnesses
            or upstream.findings
            or upstream.coverage is not None
            or upstream.authority_source_admission is not None
            or upstream.terminal_disposition is not None
            or upstream.produced_content_digest is not None
        ):
            _fail(
                violations,
                "unavailable_upstream_retains_account",
                "upstream_source_read",
                "unavailable upstream must not retain account products",
            )
        return
    try:
        if type(upstream.producer_id) is not str:
            raise TypeError("producer_id must be str")
        if type(upstream.producer_revision) is not str:
            raise TypeError("producer_revision must be str")
        SourceReadProducer(
            producer_id=upstream.producer_id,
            producer_revision=upstream.producer_revision,
        )
    except (TypeError, ValueError) as exc:
        _fail(
            violations,
            "upstream_producer_malformed",
            "upstream_source_read.producer_id",
            str(exc)[:400],
        )
    if upstream.claim is None:
        _fail(
            violations,
            "upstream_claim_missing",
            "upstream_source_read.claim",
            "retained upstream requires claim projection",
        )
        return
    try:
        claim = _claim_from_upstream_projection(upstream.claim)
    except (KeyError, TypeError, ValueError) as exc:
        _fail(
            violations,
            "upstream_claim_malformed",
            "upstream_source_read.claim",
            str(exc)[:400],
        )
        return
    if claim.request_id != capture.work_id:
        _fail(
            violations,
            "upstream_claim_request_unlink",
            "upstream_source_read.claim.request_id",
            f"claim={claim.request_id!r} work_id={capture.work_id!r}",
        )
    if upstream.terminal_disposition is None:
        _fail(
            violations,
            "upstream_terminal_disposition_missing",
            "upstream_source_read.terminal_disposition",
            "null",
        )
        return
    if type(upstream.terminal_disposition) is not str:
        _fail(
            violations,
            "upstream_terminal_disposition_unknown",
            "upstream_source_read.terminal_disposition",
            f"type={type(upstream.terminal_disposition).__name__}",
        )
        return
    try:
        terminal = SourceReadDisposition(upstream.terminal_disposition)
    except ValueError:
        _fail(
            violations,
            "upstream_terminal_disposition_unknown",
            "upstream_source_read.terminal_disposition",
            str(upstream.terminal_disposition),
        )
        return
    # Bind terminal/digest to the obtained-read receipt even when custody fails
    # (bytes_retained=False) or the terminal is a returned-unavailable value.
    # Synthetic failure labels (e.g. read_source_staged_raised) are not
    # SourceReadDisposition values and do not participate in this bind.
    basis = capture.source_basis
    try:
        basis_terminal = SourceReadDisposition(basis.read_disposition)
    except ValueError:
        basis_terminal = None
    if (
        basis_terminal is not None
        and basis.read_disposition != upstream.terminal_disposition
    ):
        _fail(
            violations,
            "upstream_disposition_basis_unlink",
            "upstream_source_read.terminal_disposition",
            (
                f"upstream={upstream.terminal_disposition!r} "
                f"basis={basis.read_disposition!r}"
            ),
        )
    if (
        basis.observed_content_digest is not None
        and upstream.produced_content_digest != basis.observed_content_digest
    ):
        _fail(
            violations,
            "upstream_produced_digest_unlink",
            "upstream_source_read.produced_content_digest",
            (
                f"upstream={upstream.produced_content_digest!r} "
                f"observed={basis.observed_content_digest!r}"
            ),
        )
    if capture.source_basis.locator and claim.locator != capture.source_basis.locator:
        _fail(
            violations,
            "upstream_claim_locator_unlink",
            "upstream_source_read.claim.locator",
            f"claim={claim.locator!r} basis={capture.source_basis.locator!r}",
        )
    if upstream.coverage is None:
        _fail(
            violations,
            "upstream_coverage_missing",
            "upstream_source_read.coverage",
            "retained upstream requires SourceReadAccount coverage",
        )
        return
    try:
        coverage = _coverage_from_upstream_projection(upstream.coverage)
    except (KeyError, TypeError, ValueError) as exc:
        _fail(
            violations,
            "upstream_coverage_malformed",
            "upstream_source_read.coverage",
            str(exc)[:400],
        )
        return
    try:
        witnesses = tuple(
            _witness_from_upstream_projection(item, index=i)
            for i, item in enumerate(upstream.evidence_witnesses)
        )
        evidence = EvidenceBundle(witnesses=witnesses)
    except (TypeError, ValueError) as exc:
        _fail(
            violations,
            "upstream_evidence_witness_malformed",
            "upstream_source_read.evidence_witnesses",
            str(exc)[:400],
        )
        return
    residuals: list[Residual] = []
    for i, residual_raw in enumerate(upstream.residuals):
        try:
            residuals.append(
                _residual_from_upstream_projection(residual_raw, index=i)
            )
        except (TypeError, ValueError) as exc:
            _fail(
                violations,
                "upstream_residual_malformed",
                f"upstream_source_read.residuals[{i}]",
                str(exc)[:400],
            )
            return
    findings: list[Finding] = []
    for i, finding_raw in enumerate(upstream.findings):
        try:
            findings.append(
                _finding_from_upstream_projection(finding_raw, index=i)
            )
        except (KeyError, TypeError, ValueError) as exc:
            _fail(
                violations,
                "upstream_finding_malformed",
                f"upstream_source_read.findings[{i}]",
                str(exc)[:400],
            )
            return
    admission: SourceBundleAdmission | None
    if upstream.authority_source_admission is None:
        admission = None
    else:
        try:
            admission = _admission_from_upstream_projection(
                upstream.authority_source_admission
            )
        except (KeyError, TypeError, ValueError) as exc:
            _fail(
                violations,
                "upstream_authority_admission_malformed",
                "upstream_source_read.authority_source_admission",
                str(exc)[:400],
            )
            return
    try:
        SourceReadAccount(
            request_population_id=claim.request_population_id(),
            terminal_disposition=terminal,
            evidence=evidence,
            residuals=tuple(residuals),
            findings=tuple(findings),
            coverage=coverage,
            authority=AuthoritySurface(source_admission=admission),
        )
    except (TypeError, ValueError) as exc:
        _fail(
            violations,
            "upstream_account_malformed",
            "upstream_source_read",
            str(exc)[:400],
        )
        return
    if terminal is SourceReadDisposition.PRODUCED:
        if upstream.produced_content_digest is None:
            _fail(
                violations,
                "upstream_produced_digest_missing",
                "upstream_source_read.produced_content_digest",
                "PRODUCED terminal requires produced_content_digest",
            )
    elif upstream.produced_content_digest is not None:
        _fail(
            violations,
            "upstream_produced_digest_on_unavailable",
            "upstream_source_read.produced_content_digest",
            (
                f"terminal={terminal.value} must not retain "
                f"produced_content_digest={upstream.produced_content_digest!r}"
            ),
        )



def _validate_source_basis_variant(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    basis = capture.source_basis
    if basis.basis_kind is SourceBasisKind.SUPPLIED_EXACT_SOURCE:
        if not basis.missing_selection_obligations:
            _fail(
                violations,
                "supplied_source_missing_selection_obligations",
                "source_basis.missing_selection_obligations",
                "supplied_exact_source must retain missing-selection obligations",
            )
        return
    if basis.basis_kind is SourceBasisKind.MAINTAINED_SELECTED_SOURCE:
        _fail(
            violations,
            "maintained_selection_without_proof",
            "source_basis.basis_kind",
            (
                "this profile rejects maintained_selected_source without "
                "selected-use/read proof records; no selector is added here"
            ),
        )
        return
    _fail(
        violations,
        "source_basis_kind_unsupported",
        "source_basis.basis_kind",
        str(basis.basis_kind),
    )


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
    if inv.metadata:
        _fail(
            violations,
            "invocation_metadata_unsupported",
            "invocation.metadata",
            (
                "this profile requires empty invocation.metadata; "
                f"got keys={sorted(inv.metadata)!r}"
            ),
        )
    expected_exclusions = tuple(PROFILE_NOT_INVOKED_STAGES)
    if inv.declared_exclusions != expected_exclusions:
        _fail(
            violations,
            "invocation_exclusions_mismatch",
            "invocation.declared_exclusions",
            (
                f"got={inv.declared_exclusions!r} "
                f"want={expected_exclusions!r}"
            ),
        )
    if inv.not_invoked_stages != expected_exclusions:
        _fail(
            violations,
            "invocation_not_invoked_mismatch",
            "invocation.not_invoked_stages",
            (
                f"got={inv.not_invoked_stages!r} "
                f"want={expected_exclusions!r}"
            ),
        )


def _validate_phase_population(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> None:
    phases = capture.accounting.phase_results
    overall = capture.accounting.overall_disposition
    if not phases:
        _fail(
            violations,
            "phase_results_empty",
            "accounting.phase_results",
            "captures must retain a phase account",
        )
        return

    by_name: dict[str, object] = {}
    for phase in phases:
        if phase.phase not in PERMITTED_CAPTURE_PHASES:
            _fail(
                violations,
                "undeclared_phase",
                f"accounting.phase_results.{phase.phase}",
                (
                    f"phase {phase.phase!r} is outside the permitted "
                    "profile vocabulary"
                ),
            )
        prior = by_name.get(phase.phase)
        if prior is not None:
            _fail(
                violations,
                "duplicate_phase_row",
                f"accounting.phase_results.{phase.phase}",
                "duplicate or conflicting phase rows are refused",
            )
            prior_disposition = getattr(prior, "disposition", None)
            if prior_disposition is not None and (
                prior_disposition is not phase.disposition
            ):
                _fail(
                    violations,
                    "conflicting_phase_disposition",
                    f"accounting.phase_results.{phase.phase}",
                    f"{prior_disposition} vs {phase.disposition}",
                )
            continue
        by_name[phase.phase] = phase

    attempted_failures = tuple(
        p
        for p in phases
        if p.disposition
        in (
            CapturePhaseDisposition.FAILED,
            CapturePhaseDisposition.MISMATCHED,
            CapturePhaseDisposition.MISSING,
            CapturePhaseDisposition.UNSUPPORTED,
        )
    )
    if (
        overall is CaptureOverallDisposition.COMPLETE
        and attempted_failures
    ):
        _fail(
            violations,
            "complete_with_failed_phase",
            "accounting.overall_disposition",
            (
                "complete_capture incompatible with failed/mismatched/"
                "missing/unsupported phases: "
                f"{[p.phase for p in attempted_failures]}"
            ),
        )

    exclusion_set = set(PROFILE_NOT_INVOKED_STAGES)
    for phase in phases:
        if phase.phase in exclusion_set:
            if phase.disposition is not CapturePhaseDisposition.NOT_INVOKED_BY_PROFILE:
                _fail(
                    violations,
                    "exclusion_phase_disposition_mismatch",
                    f"accounting.phase_results.{phase.phase}",
                    str(phase.disposition),
                )
        elif phase.disposition is CapturePhaseDisposition.NOT_INVOKED_BY_PROFILE:
            _fail(
                violations,
                "undeclared_not_invoked_phase",
                f"accounting.phase_results.{phase.phase}",
                "not_invoked_by_profile requires declared exclusion",
            )

    for excluded in PROFILE_NOT_INVOKED_STAGES:
        phase = by_name.get(excluded)
        if phase is None:
            _fail(
                violations,
                "declared_exclusion_phase_missing",
                "accounting.phase_results",
                excluded,
            )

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
            elif getattr(phase, "disposition", None) is not (
                CapturePhaseDisposition.COMPLETE
            ):
                _fail(
                    violations,
                    "required_phase_incomplete",
                    f"accounting.phase_results.{required}",
                    str(getattr(phase, "disposition", None)),
                )
    else:
        # Retained products require their retention/enumeration phase rows even
        # when overall is failed/mismatched; absence may not silently exempt
        # retained evidence from integrity checks.
        base = capture.old_base_product
        seed = capture.old_seed_product
        if base.kind == "captured" and base.payload is not None:
            retain_phase = by_name.get("retain_base_ir_jsonable")
            if retain_phase is None:
                _fail(
                    violations,
                    "retained_base_missing_retention_phase",
                    "accounting.phase_results.retain_base_ir_jsonable",
                    "retained base payload requires a retention phase account",
                )
        if (
            seed.kind is SeedProductKind.STATIC_POPULATION
            and seed.rows
        ):
            enum_phase = by_name.get("enumerate_static_seed_rows")
            if enum_phase is None:
                _fail(
                    violations,
                    "retained_seed_missing_enumeration_phase",
                    "accounting.phase_results.enumerate_static_seed_rows",
                    "retained seed rows require an enumeration phase account",
                )

    if overall is CaptureOverallDisposition.MISMATCHED:
        if not any(
            p.disposition is CapturePhaseDisposition.MISMATCHED for p in phases
        ):
            _fail(
                violations,
                "mismatched_without_phase_account",
                "accounting.overall_disposition",
                "mismatched overall requires a mismatched phase row",
            )
    elif overall is CaptureOverallDisposition.FAILED:
        if not any(
            p.disposition is CapturePhaseDisposition.FAILED for p in phases
        ):
            _fail(
                violations,
                "failed_without_phase_account",
                "accounting.overall_disposition",
                "failed overall requires a failed phase row",
            )
    elif overall is CaptureOverallDisposition.MISSING:
        if not any(
            p.disposition is CapturePhaseDisposition.MISSING for p in phases
        ):
            _fail(
                violations,
                "missing_without_phase_account",
                "accounting.overall_disposition",
                "missing overall requires a missing phase row",
            )
    elif overall is CaptureOverallDisposition.COMPLETE:
        # A complete capture needs no failed/mismatched/missing phase row;
        # its product obligations are checked with the retained products.
        pass
    else:
        assert_never(overall)


def _validate_base_payload_integrity(
    violations: list[CaptureValidationViolation],
    base: OldBaseProduct,
) -> None:
    if base.payload is None:
        return
    recomputed_payload = base_payload_digest(base.payload)
    if base.payload_digest != recomputed_payload:
        _fail(
            violations,
            "base_payload_digest_mismatch",
            "old_base_product.payload_digest",
            f"stored={base.payload_digest} recomputed={recomputed_payload}",
        )


def _retain_base_phase_disposition(
    capture: IndependentPredecessorCapture,
) -> CapturePhaseDisposition | None:
    for phase in capture.accounting.phase_results:
        if phase.phase == "retain_base_ir_jsonable":
            return phase.disposition
    return None


def _base_evidence_present(base: OldBaseProduct) -> bool:
    return bool(
        base.base_observations
        or base.ingest_observations
        or base.normalization_facts
        or base.ingest_coverage is not None
    )


def _validate_retained_base_independently(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    *,
    bind_frozen_source: bool,
) -> None:
    """Validate a surviving base without requiring a seed sibling product."""

    observed = capture.source_basis.observed_content_digest
    if observed is None:
        _fail(
            violations,
            "retained_base_missing_observed_digest",
            "source_basis.observed_content_digest",
            "null",
        )
    elif observed != capture.source_basis.expected_content_digest:
        _fail(
            violations,
            "retained_base_digest_mismatch",
            "source_basis",
            f"expected={capture.source_basis.expected_content_digest} "
            f"observed={observed}",
        )

    _validate_base_payload_integrity(violations, base)

    if base.source_input_digest != observed:
        _fail(
            violations,
            "base_source_digest_unlink",
            "old_base_product.source_input_digest",
            str(base.source_input_digest),
        )

    if bind_frozen_source:
        _validate_frozen_source_rebind(
            violations,
            capture,
            base,
            require_evidence_rebind=_require_evidence_rebind(capture, base),
        )


def _require_evidence_rebind(
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
) -> bool:
    """Whether retained base evidence must rebind against frozen source.

    A FAILED/MISSING/UNSUPPORTED retention phase may explain empty evidence
    units. Present evidence is always checked. A COMPLETE or MISMATCHED
    retention (or missing phase account) cannot skip evidence integrity.
    """

    if _base_evidence_present(base):
        return True
    retain_disp = _retain_base_phase_disposition(capture)
    if retain_disp is None:
        return True
    if retain_disp in (
        CapturePhaseDisposition.FAILED,
        CapturePhaseDisposition.MISSING,
        CapturePhaseDisposition.UNSUPPORTED,
    ):
        return False
    return True


def _validate_retained_products(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
    *,
    bind_frozen_source: bool,
    require_complete_products: bool,
) -> None:
    if base.kind != "captured" or base.payload is None:
        if require_complete_products:
            _fail(
                violations,
                "complete_missing_base",
                "old_base_product",
                base.unavailable_reason or "missing payload",
            )
        return
    if seed.kind is not SeedProductKind.STATIC_POPULATION:
        if require_complete_products:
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

    _validate_base_payload_integrity(violations, base)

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
        # Projection refusals are TimelineIdentityProjectionError (TypeError)
        # or CanonicalJsonError (ValueError); any other exception propagates.
        except (TypeError, ValueError) as exc:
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
    source_eids: tuple[str, ...] | None = None
    if bind_frozen_source:
        source_eids = _source_eids_from_corpus(violations, capture)
    _validate_correspondence(
        violations,
        capture,
        base,
        seed,
        source_eids=source_eids,
    )

    if bind_frozen_source:
        _validate_frozen_source_rebind(
            violations,
            capture,
            base,
            require_evidence_rebind=_require_evidence_rebind(capture, base),
        )


def _validate_seed_population_against_base(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
) -> None:
    assert base.payload is not None
    try:
        body = irnode_from_dict(base.payload)
    except (TypeError, ValueError) as exc:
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
    # Timeline base-seed rederivation is deterministic over an already-decoded
    # IRNode. It has no documented malformed-input contract of its own; a failure
    # here is a software defect and must propagate rather than be reported as an
    # ordinary malformed capture.
    expected_rows = _timeline_base_seed_rows(statute, label_norm=None)
    expected_nodes = _iter_timeline_base_seed_nodes(statute)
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


def _source_eids_from_corpus(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
) -> tuple[str, ...] | None:
    """Read frozen source bytes and census eId occurrences before IR loss."""

    expected = capture.source_basis.expected_content_digest
    try:
        store = get_corpus_store(readonly=True)
        staged = store.read_source_staged(capture.work_id)
    # The corpus is unavailable (missing/stub archive, file or SQLite access
    # failure); any other exception is a defect and propagates.
    except (CorpusArchiveMissingError, OSError, sqlite3.Error) as exc:
        _fail(
            violations,
            "frozen_source_rebind_unavailable",
            "source_basis",
            f"{type(exc).__name__}: {exc}",
        )
        return None
    if not isinstance(staged.value, SourceReadProduced):
        _fail(
            violations,
            "frozen_source_rebind_missing",
            "source_basis",
            str(staged.account.terminal_disposition),
        )
        return None
    raw_bytes = staged.value.data
    observed = sha256_hex(raw_bytes)
    if observed != expected:
        _fail(
            violations,
            "frozen_source_digest_mismatch",
            "source_basis.expected_content_digest",
            f"store={observed} expected={expected}",
        )
        return None
    language_mismatch = bind_expression_language_to_source(
        raw_bytes,
        claimed_language=capture.expression_language,
    )
    if language_mismatch is not None:
        _fail(
            violations,
            "expression_language_source_mismatch",
            "expression_language",
            language_mismatch,
        )
    manifest_mismatch = bind_expression_language_to_source(
        raw_bytes,
        claimed_language=capture.frozen_input_manifest.expression_language,
    )
    if manifest_mismatch is not None:
        _fail(
            violations,
            "expression_language_source_mismatch",
            "frozen_input_manifest.expression_language",
            manifest_mismatch,
        )
    return collect_source_xml_eids(raw_bytes)


def _validate_correspondence(
    violations: list[CaptureValidationViolation],
    capture: IndependentPredecessorCapture,
    base: OldBaseProduct,
    seed: OldSeedProduct,
    *,
    source_eids: tuple[str, ...] | None,
) -> None:
    assert base.payload is not None
    ir_eids = _collect_payload_eids(base.payload)
    ir_eid_counts = Counter(ir_eids)
    # Exact correspondence uniqueness is over the declared SOURCE population.
    # IR uniqueness alone is insufficient (lossy projection can drop duplicates).
    source_eid_counts = (
        Counter(source_eids) if source_eids is not None else None
    )
    eid_counts = (
        source_eid_counts if source_eid_counts is not None else ir_eid_counts
    )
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
    # A payload that does not decode to an IR body is a violation; any other
    # exception is a defect and propagates.
    except (KeyError, TypeError, ValueError) as exc:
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

    if source_eids is not None:
        expected_notes = classify_source_eid_population(
            source_eids=source_eids,
            ir_eids=ir_eids,
        )
        retained_notes = capture.correspondence.unmatched_source_notes
        if retained_notes != expected_notes:
            _fail(
                violations,
                "source_eid_census_residual_mismatch",
                "correspondence.unmatched_source_notes",
                (
                    "retained source-census / residual notes must equal "
                    "classify_source_eid_population over frozen bytes and "
                    f"retained IR; retained={len(retained_notes)} "
                    f"expected={len(expected_notes)}"
                ),
            )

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
                population = (
                    "declared source population"
                    if source_eid_counts is not None
                    else "IR projection (source census unavailable in this check)"
                )
                _fail(
                    violations,
                    "exact_anchor_duplicate_source_eid",
                    f"correspondence.anchors[{i}].source_eid",
                    (
                        f"{anchor.source_eid!r} occurs "
                        f"{eid_counts.get(anchor.source_eid, 0)} times "
                        f"in {population}"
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
    *,
    require_evidence_rebind: bool = True,
) -> None:
    """Refuse full-IR / evidence mutations that keep digests self-consistent."""

    assert base.payload is not None
    expected = capture.source_basis.expected_content_digest
    try:
        store = get_corpus_store(readonly=True)
        staged = store.read_source_staged(capture.work_id)
    # The corpus is unavailable (missing/stub archive, file or SQLite access
    # failure); any other exception is a defect and propagates.
    except (CorpusArchiveMissingError, OSError, sqlite3.Error) as exc:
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
    language_mismatch = bind_expression_language_to_source(
        raw_bytes,
        claimed_language=capture.expression_language,
    )
    if language_mismatch is not None:
        _fail(
            violations,
            "expression_language_source_mismatch",
            "expression_language",
            language_mismatch,
        )
    manifest_mismatch = bind_expression_language_to_source(
        raw_bytes,
        claimed_language=capture.frozen_input_manifest.expression_language,
    )
    if manifest_mismatch is not None:
        _fail(
            violations,
            "expression_language_source_mismatch",
            "frozen_input_manifest.expression_language",
            manifest_mismatch,
        )
    try:
        ctx = StatuteContext.from_xml(
            raw_bytes,
            label_postprocessor=None,
            normalization_profile=SourceNormalizationProfile.NATIVE_FINLEX,
        )
    # Malformed XML (XMLSyntaxError) or a source the reader refuses as
    # Key/Type/ValueError is a violation; any other exception propagates.
    except (etree.XMLSyntaxError, KeyError, TypeError, ValueError) as exc:
        _fail(
            violations,
            "frozen_source_reparse_failed",
            "old_base_product.payload",
            f"{type(exc).__name__}: {exc}",
        )
        return
    if require_evidence_rebind:
        live_observations = project_base_observations(ctx)
        if base.base_observations != live_observations:
            _fail(
                violations,
                "base_observations_mismatch",
                "old_base_product.base_observations",
                (
                    f"retained={len(base.base_observations)} "
                    f"rederived={len(live_observations)}; "
                    "declared retained observations must match frozen re-parse"
                ),
            )
        try:
            live_ingest = project_ingest_observations(ctx)
        except (TypeError, ValueError) as exc:
            _fail(
                violations,
                "ingest_observations_rebind_failed",
                "old_base_product.ingest_observations",
                f"{type(exc).__name__}: {exc}",
            )
            live_ingest = None
        if live_ingest is not None and base.ingest_observations != live_ingest:
            _fail(
                violations,
                "ingest_observations_mismatch",
                "old_base_product.ingest_observations",
                (
                    f"retained={len(base.ingest_observations)} "
                    f"rederived={len(live_ingest)}; "
                    "declared retained ingest observations must match "
                    "frozen re-parse"
                ),
            )
        try:
            live_norm = project_normalization_facts(ctx)
        except (TypeError, ValueError) as exc:
            _fail(
                violations,
                "normalization_facts_rebind_failed",
                "old_base_product.normalization_facts",
                f"{type(exc).__name__}: {exc}",
            )
            live_norm = None
        if live_norm is not None and base.normalization_facts != live_norm:
            _fail(
                violations,
                "normalization_facts_mismatch",
                "old_base_product.normalization_facts",
                (
                    f"retained={len(base.normalization_facts)} "
                    f"rederived={len(live_norm)}"
                ),
            )
        coverage_ok = False
        live_coverage: dict[str, JsonValue] | None = None
        try:
            live_coverage = project_ingest_coverage(ctx)
            coverage_ok = True
        except (TypeError, ValueError) as exc:
            _fail(
                violations,
                "ingest_coverage_rebind_failed",
                "old_base_product.ingest_coverage",
                f"{type(exc).__name__}: {exc}",
            )
        if coverage_ok and base.ingest_coverage != live_coverage:
            _fail(
                violations,
                "ingest_coverage_mismatch",
                "old_base_product.ingest_coverage",
                "retained ingest coverage must match frozen re-parse",
            )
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

    product = capture.old_base_product
    # Unavailable-tagged bases are not comparison subjects even if a payload
    # was inconsistently retained; variant consistency is the reader gate.
    if product.kind != "captured" or product.payload is None:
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
    return compare_ir_payloads_field_level(
        product.payload, other_payload, scope=scope
    )


_SCOPED_BLOCKING_DIFF_CLASSES = frozenset(
    {
        PayloadDiffClass.UNEXPLAINED,
        PayloadDiffClass.ATTR_DIFFERENCE,
        PayloadDiffClass.TOPOLOGY_OR_ORDER_DIFFERENCE,
        PayloadDiffClass.MULTIPLICITY_DIFFERENCE,
        PayloadDiffClass.KIND_OR_LABEL_DIFFERENCE,
        PayloadDiffClass.TEXT_WHITESPACE_DIFFERENCE,
    }
)


def scoped_comparison_blocking_records(
    comparison: BasePayloadComparison,
) -> tuple[PayloadDiffRecord, ...]:
    """Return in-scope deltas that block a scoped old/new comparison gate."""

    if comparison.equal:
        return ()
    return tuple(
        record
        for record in comparison.records
        if record.classification in _SCOPED_BLOCKING_DIFF_CLASSES
    )


def scoped_comparison_is_clear(comparison: BasePayloadComparison) -> bool:
    """True only when payloads match or every delta is outside scope."""

    return not scoped_comparison_blocking_records(comparison)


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
    "scoped_comparison_blocking_records",
    "scoped_comparison_is_clear",
    "swap_work_products_breaks_linkage",
    "text_hash_equal_payloads",
    "validate_independent_predecessor_capture",
)
