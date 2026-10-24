"""Capture profile ``fi_native_xml_static_seed_capture_v1``.

Read-only consume of incumbent ``StatuteContext.from_xml`` (NATIVE_FINLEX) and
``_timeline_base_seed_rows``. Does not call ``prepare_replay_plan``, genesis
producers, or timeline compilation. Emission remains BANK.
"""

import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Literal

from lawvm.core.ir import IRStatute
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.timeline_identity import timeline_identity_hash
from lawvm.core.timeline_occurrence import (
    _iter_timeline_base_seed_nodes,
    _timeline_base_seed_rows,
)
from lawvm.corpus_store import get_corpus_store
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
    SeedDateState,
    SeedProductKind,
    SourceBasisKind,
    SourceBasisRecord,
    SourceToOldAnchor,
)
from lawvm.finland.independent_predecessor_capture.constants import (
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
    FOUR_A_NOT_CLEARED,
    PRECOMMITTED_NATIVE_DIGESTS,
    SCHEMA_ID,
    SUPPLIED_PREMISE_NATIVE_DIGESTS,
)
from lawvm.finland.independent_predecessor_capture.project import (
    base_payload_digest,
    compute_artifact_digest,
    sha256_hex,
    seed_vector_digest,
)
from lawvm.finland.source_normalize import SourceNormalizationProfile
from lawvm.finland.statute import StatuteContext
from lawvm.substrate.canonical_json import JsonValue


_NOT_INVOKED = (
    "prepare_replay_plan",
    "extract_inline_corrections",
    "load_spine_base_ir",
    "pdf_supplement_acquisition",
    "paired_expression_projection",
    "compile_timelines_ex",
    "from_xml_with_body_source",
)


def _expected_digest_for(
    work_id: str,
) -> tuple[str, Literal["int_p_review_precommit", "supplied_exact_source_premise"]]:
    if work_id in PRECOMMITTED_NATIVE_DIGESTS:
        return PRECOMMITTED_NATIVE_DIGESTS[work_id], "int_p_review_precommit"
    if work_id in SUPPLIED_PREMISE_NATIVE_DIGESTS:
        return (
            SUPPLIED_PREMISE_NATIVE_DIGESTS[work_id],
            "supplied_exact_source_premise",
        )
    raise KeyError(
        f"no frozen expected digest for work_id={work_id!r}; refuse capture"
    )


def _revision_alias(work_id: str, digest: str) -> str:
    return f"rev:farchive:{work_id}:{digest[:16]}"


def _norm_fact_projection(fact: object) -> dict[str, JsonValue]:
    kind = getattr(fact, "kind_value", None)
    if kind is None:
        kind = str(getattr(fact, "kind", ""))
    basis = getattr(fact, "basis", None)
    return {
        "statute_id": str(getattr(fact, "statute_id", "")),
        "kind": str(kind),
        "basis": str(basis) if basis is not None else "",
        "before": str(getattr(fact, "before", "")),
        "after": str(getattr(fact, "after", "")),
        "explanation": str(getattr(fact, "explanation", "")),
        "path": list(getattr(fact, "path", ()) or ()),
    }


def _ingest_observations(ctx: StatuteContext) -> tuple[dict[str, JsonValue], ...]:
    raw = ctx.ingest_metadata.get("xml_ingest_observations")
    if raw is None:
        return ()
    if isinstance(raw, tuple):
        return tuple(dict(item) for item in raw if isinstance(item, Mapping))
    if isinstance(raw, list):
        return tuple(dict(item) for item in raw if isinstance(item, Mapping))
    return ()


def _ingest_coverage(ctx: StatuteContext) -> dict[str, JsonValue] | None:
    raw = ctx.ingest_metadata.get("xml_ingest_coverage")
    if raw is None:
        return None
    if isinstance(raw, Mapping):
        return dict(raw)
    return None


def _node_eid(attrs: Mapping[str, object] | None) -> str | None:
    if not attrs:
        return None
    for key in ("eId", "eid", "id"):
        value = attrs.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def resolve_code_commit(*, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("LAWVM_CAPTURE_CODE_COMMIT")
    if env:
        return env
    head = Path(".git/HEAD")
    if head.exists():
        text = head.read_text(encoding="utf-8").strip()
        if text.startswith("ref:"):
            ref = text.split(" ", 1)[1].strip()
            ref_path = Path(".git") / ref
            if ref_path.exists():
                return ref_path.read_text(encoding="utf-8").strip()
        elif len(text) >= 40:
            return text
    return "unknown"


def resolve_lockfile_identity(*, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    lock = Path("uv.lock")
    if lock.exists():
        return f"sha256:{sha256_hex(lock.read_bytes())}"
    return "uv.lock:missing"


def capture_native_xml_static_seed(
    work_id: str,
    *,
    code_commit: str | None = None,
    dependency_lockfile_identity: str | None = None,
    expression_language: str = "fi",
) -> IndependentPredecessorCapture:
    """Capture one work under the native-XML / static-seed profile.

    Requires ``LAWVM_TRANSPARENT_CACHE_ONLY=1`` (recorded). Opens the corpus
    readonly. Never refreshes expected digests on mismatch and never reselects.
    """

    cache_only = os.environ.get("LAWVM_TRANSPARENT_CACHE_ONLY", "1")
    if cache_only != "1":
        raise RuntimeError(
            "LAWVM_TRANSPARENT_CACHE_ONLY must be '1' for this capture profile; "
            f"got {cache_only!r}"
        )

    expected_digest, digest_provenance = _expected_digest_for(work_id)
    commit = resolve_code_commit(explicit=code_commit)
    lock_id = resolve_lockfile_identity(explicit=dependency_lockfile_identity)
    revision_alias = _revision_alias(work_id, expected_digest)
    request_identity = (
        f"{CAPTURE_PROFILE_ID}:{work_id}:{expected_digest}:{commit[:16]}"
    )
    precommit_ref = DIGEST_PRECOMMIT_REF.get(work_id, "unspecified_precommit")

    phases: list[CapturePhaseResult] = []
    execution_receipt: dict[str, JsonValue] = {
        "transparent_cache_only": True,
        "corpus_readonly": True,
        "full_prepare_replay_plan": False,
        "compiled_timeline_seeds": False,
        "checked_finland_base_origin": False,
        "original_enactment_proved": False,
        "lawvm_transparent_cache_only_env": cache_only,
    }

    manifest = FrozenInputManifest(
        purpose=(
            "independent_predecessor_old_base_ir_and_static_seed_rows"
        ),
        work_id=work_id,
        expected_content_digest=expected_digest,
        expression_language=expression_language,
        expression_role_premise=(
            "supplied_exact_native_xml_bytes_not_maintained_base_selection"
        ),
        revision_alias=revision_alias,
        precommit_record_reference=precommit_ref,
        digest_provenance=digest_provenance,
        transparent_cache_only=True,
        corpus_readonly=True,
    )

    horizon = HorizonAssessment(
        original_request_horizon="OriginalEnactmentSourceHorizon",
        assessed_label=AssessedSourceHorizon.UNRESOLVED,
        evidence_kind=HorizonEvidenceKind.DIGEST_READ_BINDING_ONLY,
        evidence_refs=(
            precommit_ref,
            ENTRYPOINT_READ_STAGED,
        ),
        subject_scope=f"work:{work_id}:native_xml_bytes",
        assessor_rule=(
            "fi.independent_predecessor_capture.horizon."
            "digest_read_binding_does_not_prove_original_enactment"
        ),
        unresolved_or_contradicted_reasons=(
            "digest/read binding establishes byte correspondence only",
            "no reviewed_source_regime_horizon evidence for this profile",
            "request OriginalEnactmentSourceHorizon remains a claim, not proof",
        ),
    )

    store = get_corpus_store(readonly=True)
    phases.append(
        CapturePhaseResult(
            phase="open_corpus_store",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=f"{ENTRYPOINT_CORPUS_STORE}(readonly=True)",
        )
    )

    staged = store.read_source_staged(work_id)
    claim = staged.claim
    disposition = str(staged.account.terminal_disposition)
    provider_profile_id = claim.provider_profile_id
    source_role = claim.source_role
    locator = claim.locator
    source_lane = claim.source_lane

    if not isinstance(staged.value, SourceReadProduced):
        reason = getattr(staged.value, "reason", disposition)
        snippet = str(reason)[:400]
        phases.append(
            CapturePhaseResult(
                phase="read_source_staged",
                disposition=CapturePhaseDisposition.MISSING,
                detail=disposition,
                diagnostic_snippet=snippet,
            )
        )
        return _finalize_failure(
            work_id=work_id,
            expression_language=expression_language,
            commit=commit,
            lock_id=lock_id,
            request_identity=request_identity,
            execution_receipt=execution_receipt,
            manifest=manifest,
            horizon=horizon,
            phases=phases,
            overall=CaptureOverallDisposition.MISSING,
            basis=SourceBasisRecord(
                basis_kind=SourceBasisKind.SUPPLIED_EXACT_SOURCE,
                work_id=work_id,
                claimed_revision_id=revision_alias,
                revision_label_origin=(
                    "witness_local_rev:farchive_alias_not_publisher_revision"
                ),
                expected_content_digest=expected_digest,
                observed_content_digest=None,
                read_owner=ENTRYPOINT_READ_STAGED,
                read_disposition=disposition,
                provider_profile_id=provider_profile_id,
                source_role_observed=source_role,
                locator=locator,
                source_lane=source_lane,
                bytes_retained=False,
                missing_selection_obligations=(
                    "no_maintained_base_use_binding_for_this_work",
                    "capture_uses_supplied_exact_source_request_only",
                ),
            ),
            unavailable_reason=snippet,
        )

    raw_bytes = staged.value.data
    observed_digest = sha256_hex(raw_bytes)
    phases.append(
        CapturePhaseResult(
            phase="read_source_staged",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=f"bytes={len(raw_bytes)}",
        )
    )

    basis = SourceBasisRecord(
        basis_kind=SourceBasisKind.SUPPLIED_EXACT_SOURCE,
        work_id=work_id,
        claimed_revision_id=revision_alias,
        revision_label_origin=(
            "witness_local_rev:farchive_alias_not_publisher_revision"
        ),
        expected_content_digest=expected_digest,
        observed_content_digest=observed_digest,
        read_owner=ENTRYPOINT_READ_STAGED,
        read_disposition=disposition,
        provider_profile_id=provider_profile_id,
        source_role_observed=source_role,
        locator=locator,
        source_lane=source_lane,
        bytes_retained=True,
        missing_selection_obligations=(
            "no_maintained_base_use_binding_for_this_work",
            "capture_uses_supplied_exact_source_request_only",
            "observed_source_role_is_store_label_not_base_selection_evidence",
        ),
    )

    if observed_digest != expected_digest:
        phases.append(
            CapturePhaseResult(
                phase="digest_precommit_bind",
                disposition=CapturePhaseDisposition.MISMATCHED,
                detail=(
                    f"expected={expected_digest} observed={observed_digest}"
                ),
                diagnostic_snippet=(
                    f"work_id={work_id} digest mismatch; refuse refresh"
                ),
            )
        )
        return _finalize_failure(
            work_id=work_id,
            expression_language=expression_language,
            commit=commit,
            lock_id=lock_id,
            request_identity=request_identity,
            execution_receipt=execution_receipt,
            manifest=manifest,
            horizon=horizon,
            phases=phases,
            overall=CaptureOverallDisposition.MISMATCHED,
            basis=basis,
            unavailable_reason=(
                "observed digest contradicts frozen expected digest; "
                "products not constructed"
            ),
        )

    phases.append(
        CapturePhaseResult(
            phase="digest_precommit_bind",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail="expected_digest_matches_observed",
        )
    )

    try:
        ctx = StatuteContext.from_xml(
            raw_bytes,
            label_postprocessor=None,
            normalization_profile=SourceNormalizationProfile.NATIVE_FINLEX,
        )
    except Exception as exc:  # noqa: BLE001 — retain named phase failure
        snippet = f"{type(exc).__name__}: {exc}"[:400]
        phases.append(
            CapturePhaseResult(
                phase="statute_context_from_xml",
                disposition=CapturePhaseDisposition.FAILED,
                detail=type(exc).__name__,
                diagnostic_snippet=snippet,
            )
        )
        return _finalize_failure(
            work_id=work_id,
            expression_language=expression_language,
            commit=commit,
            lock_id=lock_id,
            request_identity=request_identity,
            execution_receipt=execution_receipt,
            manifest=manifest,
            horizon=horizon,
            phases=phases,
            overall=CaptureOverallDisposition.FAILED,
            basis=basis,
            unavailable_reason=snippet,
        )

    phases.append(
        CapturePhaseResult(
            phase="statute_context_from_xml",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=ENTRYPOINT_FROM_XML,
        )
    )

    payload = ctx.base_ir.to_jsonable_dict()
    payload_json: dict[str, JsonValue] = dict(payload)
    payload_digest = base_payload_digest(payload_json)
    content_hash = irnode_content_hash(ctx.base_ir)
    discrepancy = ctx.id != work_id

    base_product = OldBaseProduct(
        kind="captured",
        payload=payload_json,
        payload_digest=payload_digest,
        irnode_content_hash=content_hash,
        statute_context_id=ctx.id,
        title=ctx.title,
        issue_date_observation=ctx.issue_date,
        work_id_requested=work_id,
        work_identity_discrepancy=discrepancy,
        normalization_facts=tuple(
            _norm_fact_projection(fact) for fact in ctx.source_normalization_facts
        ),
        ingest_observations=_ingest_observations(ctx),
        ingest_coverage=_ingest_coverage(ctx),
        source_input_digest=observed_digest,
    )
    phases.append(
        CapturePhaseResult(
            phase="retain_base_ir_jsonable",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=ENTRYPOINT_IR_TO_JSON,
        )
    )

    statute = IRStatute(
        statute_id=work_id,
        title=ctx.title,
        body=ctx.base_ir,
        supplements=(),
        metadata={},
    )
    seed_rows_raw = _timeline_base_seed_rows(statute, label_norm=None)
    seed_nodes = _iter_timeline_base_seed_nodes(statute)
    if len(seed_rows_raw) != len(seed_nodes):
        phases.append(
            CapturePhaseResult(
                phase="enumerate_static_seed_rows",
                disposition=CapturePhaseDisposition.FAILED,
                detail="seed_row_node_count_mismatch",
                diagnostic_snippet=(
                    f"rows={len(seed_rows_raw)} nodes={len(seed_nodes)}"
                ),
            )
        )
        return _finalize_failure(
            work_id=work_id,
            expression_language=expression_language,
            commit=commit,
            lock_id=lock_id,
            request_identity=request_identity,
            execution_receipt=execution_receipt,
            manifest=manifest,
            horizon=horizon,
            phases=phases,
            overall=CaptureOverallDisposition.FAILED,
            basis=basis,
            unavailable_reason="seed row/node multiplicity mismatch",
            base_product=base_product,
        )

    seed_rows: list[JsonValue] = []
    row_roots: list[str] = []
    anchors: list[SourceToOldAnchor] = []
    for index, (row, (address, node)) in enumerate(
        zip(seed_rows_raw, seed_nodes, strict=True)
    ):
        if not isinstance(row, dict):
            phases.append(
                CapturePhaseResult(
                    phase="enumerate_static_seed_rows",
                    disposition=CapturePhaseDisposition.FAILED,
                    detail="non_object_seed_row",
                    diagnostic_snippet=f"index={index}",
                )
            )
            return _finalize_failure(
                work_id=work_id,
                expression_language=expression_language,
                commit=commit,
                lock_id=lock_id,
                request_identity=request_identity,
                execution_receipt=execution_receipt,
                manifest=manifest,
                horizon=horizon,
                phases=phases,
                overall=CaptureOverallDisposition.FAILED,
                basis=basis,
                unavailable_reason=f"non-object seed row at {index}",
                base_product=base_product,
            )
        identity_root = timeline_identity_hash(row)
        node_hash = irnode_content_hash(node)
        content_root = row.get("content_root")
        if content_root != node_hash:
            phases.append(
                CapturePhaseResult(
                    phase="bind_seed_rows_to_nodes",
                    disposition=CapturePhaseDisposition.FAILED,
                    detail="content_root_mismatch",
                    diagnostic_snippet=(
                        f"index={index} row={content_root} node={node_hash}"
                    ),
                )
            )
            return _finalize_failure(
                work_id=work_id,
                expression_language=expression_language,
                commit=commit,
                lock_id=lock_id,
                request_identity=request_identity,
                execution_receipt=execution_receipt,
                manifest=manifest,
                horizon=horizon,
                phases=phases,
                overall=CaptureOverallDisposition.FAILED,
                basis=basis,
                unavailable_reason="seed content_root != node hash",
                base_product=base_product,
            )
        seed_rows.append(row)
        row_roots.append(identity_root)
        kind_value = (
            node.kind.value if hasattr(node.kind, "value") else str(node.kind)
        )
        anchors.append(
            SourceToOldAnchor(
                seed_row_index=index,
                address_projection=row.get("address"),
                content_root=str(content_root),
                identity_root=identity_root,
                node_kind=kind_value,
                node_label=node.label,
                source_eid=_node_eid(node.attrs),
                anchor_status=CorrespondenceStatus.EXACT_ANCHOR,
                detail="incumbent_seed_walk_address_node_pair",
            )
        )

    vector_digest = seed_vector_digest(seed_rows)
    seed_product = OldSeedProduct(
        kind=SeedProductKind.STATIC_POPULATION,
        rows=tuple(seed_rows),
        row_identity_roots=tuple(row_roots),
        vector_digest=vector_digest,
        row_count=len(seed_rows),
        linked_ir_statute_id=work_id,
        linked_base_payload_digest=payload_digest,
        timeline_account=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        effective_seed_date=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        enacted_seed_date=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        seed_status=SeedDateState.NOT_COMPUTED_BY_PROFILE,
    )
    phases.append(
        CapturePhaseResult(
            phase="enumerate_static_seed_rows",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=f"rows={len(seed_rows)}",
        )
    )
    phases.append(
        CapturePhaseResult(
            phase="bind_seed_rows_to_nodes",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=ENTRYPOINT_SEED_NODES,
        )
    )
    for stage in _NOT_INVOKED:
        phases.append(
            CapturePhaseResult(
                phase=stage,
                disposition=CapturePhaseDisposition.NOT_INVOKED_BY_PROFILE,
                detail="declared_exclusion",
            )
        )

    invocation = InvocationRecord(
        corpus_store_entrypoint=ENTRYPOINT_CORPUS_STORE,
        read_entrypoint=ENTRYPOINT_READ_STAGED,
        from_xml_entrypoint=ENTRYPOINT_FROM_XML,
        ir_projection_entrypoint=ENTRYPOINT_IR_TO_JSON,
        ir_statute_entrypoint=ENTRYPOINT_IR_STATUTE,
        seed_rows_entrypoint=ENTRYPOINT_SEED_ROWS,
        seed_nodes_entrypoint=ENTRYPOINT_SEED_NODES,
        seed_identity_entrypoint=ENTRYPOINT_SEED_IDENTITY,
        normalization_profile=str(SourceNormalizationProfile.NATIVE_FINLEX),
        label_postprocessor="None",
        seed_label_normalization="None",
        ir_statute_id=work_id,
        ir_statute_title=ctx.title,
        supplements=(),
        metadata={},
        declared_exclusions=_NOT_INVOKED,
        not_invoked_stages=_NOT_INVOKED,
    )
    outside_notes = [
        "full_old_tree_and_seed_vector_retained_not_trimmed_to_new_sections",
    ]
    if work_id == "1990/1295":
        outside_notes.append(
            "bss_full_work_withheld_or_abridged_gap_is_source_set_fact;"
            "incumbent_ir_product_here_is_not_cleared_horizon_or_legal_absence"
        )
        outside_notes.append(
            "later_1997_29_must_not_be_retrojected_into_this_1990_1295_base"
        )
    correspondence = CorrespondenceRecord(
        scope="incumbent_static_seed_walk_full_base",
        anchors=tuple(anchors),
        unmatched_source_notes=(),
        old_only_or_outside_scope_notes=tuple(outside_notes),
    )
    accounting = CaptureAccounting(
        requested_work_id=work_id,
        capture_profile=CAPTURE_PROFILE_ID,
        overall_disposition=CaptureOverallDisposition.COMPLETE,
        phase_results=tuple(phases),
    )
    capture = IndependentPredecessorCapture(
        schema=SCHEMA_ID,
        capture_profile=CAPTURE_PROFILE_ID,
        capture_profile_version=CAPTURE_PROFILE_VERSION,
        code_commit=commit,
        dependency_lockfile_identity=lock_id,
        work_id=work_id,
        expression_language=expression_language,
        capture_request_identity=request_identity,
        execution_receipt=execution_receipt,
        emission=EMISSION_BANK,
        serving=False,
        replay_authorized=False,
        checked_origin=CHECKED_ORIGIN_NOT_MINTED,
        four_a=FOUR_A_NOT_CLEARED,
        frozen_input_manifest=manifest,
        source_basis=basis,
        horizon_assessment=horizon,
        invocation=invocation,
        old_base_product=base_product,
        old_seed_product=seed_product,
        correspondence=correspondence,
        accounting=accounting,
        artifact_digest="",
    )
    return replace(capture, artifact_digest=compute_artifact_digest(capture))


def _empty_invocation(work_id: str) -> InvocationRecord:
    return InvocationRecord(
        corpus_store_entrypoint=ENTRYPOINT_CORPUS_STORE,
        read_entrypoint=ENTRYPOINT_READ_STAGED,
        from_xml_entrypoint=ENTRYPOINT_FROM_XML,
        ir_projection_entrypoint=ENTRYPOINT_IR_TO_JSON,
        ir_statute_entrypoint=ENTRYPOINT_IR_STATUTE,
        seed_rows_entrypoint=ENTRYPOINT_SEED_ROWS,
        seed_nodes_entrypoint=ENTRYPOINT_SEED_NODES,
        seed_identity_entrypoint=ENTRYPOINT_SEED_IDENTITY,
        normalization_profile=str(SourceNormalizationProfile.NATIVE_FINLEX),
        label_postprocessor="None",
        seed_label_normalization="None",
        ir_statute_id=work_id,
        ir_statute_title="",
        supplements=(),
        metadata={},
        declared_exclusions=_NOT_INVOKED,
        not_invoked_stages=_NOT_INVOKED,
    )


def _finalize_failure(
    *,
    work_id: str,
    expression_language: str,
    commit: str,
    lock_id: str,
    request_identity: str,
    execution_receipt: dict[str, JsonValue],
    manifest: FrozenInputManifest,
    horizon: HorizonAssessment,
    phases: list[CapturePhaseResult],
    overall: CaptureOverallDisposition,
    basis: SourceBasisRecord,
    unavailable_reason: str,
    base_product: OldBaseProduct | None = None,
) -> IndependentPredecessorCapture:
    if base_product is None:
        base_product = OldBaseProduct(
            kind="unavailable",
            payload=None,
            payload_digest=None,
            irnode_content_hash=None,
            statute_context_id=None,
            title=None,
            issue_date_observation=None,
            work_id_requested=work_id,
            work_identity_discrepancy=False,
            normalization_facts=(),
            ingest_observations=(),
            ingest_coverage=None,
            source_input_digest=basis.observed_content_digest,
            unavailable_reason=unavailable_reason,
        )
    seed_product = OldSeedProduct(
        kind=SeedProductKind.UNAVAILABLE,
        rows=(),
        row_identity_roots=(),
        vector_digest=None,
        row_count=0,
        linked_ir_statute_id=None,
        linked_base_payload_digest=None,
        timeline_account=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        effective_seed_date=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        enacted_seed_date=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        seed_status=SeedDateState.NOT_COMPUTED_BY_PROFILE,
        unavailable_reason=unavailable_reason,
    )
    for stage in _NOT_INVOKED:
        if all(p.phase != stage for p in phases):
            phases.append(
                CapturePhaseResult(
                    phase=stage,
                    disposition=CapturePhaseDisposition.NOT_INVOKED_BY_PROFILE,
                    detail="declared_exclusion",
                )
            )
    capture = IndependentPredecessorCapture(
        schema=SCHEMA_ID,
        capture_profile=CAPTURE_PROFILE_ID,
        capture_profile_version=CAPTURE_PROFILE_VERSION,
        code_commit=commit,
        dependency_lockfile_identity=lock_id,
        work_id=work_id,
        expression_language=expression_language,
        capture_request_identity=request_identity,
        execution_receipt=execution_receipt,
        emission=EMISSION_BANK,
        serving=False,
        replay_authorized=False,
        checked_origin=CHECKED_ORIGIN_NOT_MINTED,
        four_a=FOUR_A_NOT_CLEARED,
        frozen_input_manifest=manifest,
        source_basis=basis,
        horizon_assessment=horizon,
        invocation=_empty_invocation(work_id),
        old_base_product=base_product,
        old_seed_product=seed_product,
        correspondence=CorrespondenceRecord(
            scope="incumbent_static_seed_walk_full_base",
            anchors=(),
            unmatched_source_notes=(),
            old_only_or_outside_scope_notes=(),
        ),
        accounting=CaptureAccounting(
            requested_work_id=work_id,
            capture_profile=CAPTURE_PROFILE_ID,
            overall_disposition=overall,
            phase_results=tuple(phases),
        ),
        artifact_digest="",
    )
    return replace(capture, artifact_digest=compute_artifact_digest(capture))
