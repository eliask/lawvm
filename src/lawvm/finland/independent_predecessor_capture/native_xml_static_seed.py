"""Capture profile ``fi_native_xml_static_seed_capture_v1``.

Read-only consume of incumbent ``StatuteContext.from_xml`` (NATIVE_FINLEX) and
``_timeline_base_seed_rows``. Does not call ``prepare_replay_plan``, genesis
producers, or timeline compilation. Emission remains BANK.
"""

import os
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Literal

from lxml import etree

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
    PRECOMMITTED_NATIVE_DIGESTS,
    PROFILE_NOT_INVOKED_STAGES,
    REVISION_LABEL_ORIGIN,
    SCHEMA_ID,
    SUPPLIED_PREMISE_NATIVE_DIGESTS,
)
from lawvm.finland.independent_predecessor_capture.project import (
    base_payload_digest,
    compute_artifact_digest,
    sha256_hex,
    seed_vector_digest,
)
from lawvm.substrate.roots import RootError
from lawvm.finland.source_language import (
    TargetVersionLanguage,
    source_expression_language_witness,
)
from lawvm.finland.source_normalize import SourceNormalizationProfile
from lawvm.finland.statute import StatuteContext
from lawvm.substrate.canonical_json import JsonValue


_NOT_INVOKED = PROFILE_NOT_INVOKED_STAGES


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
    """Project one normalization fact; refuse missing required fields."""

    if not hasattr(fact, "statute_id"):
        raise TypeError(
            "SourceNormalizationFact missing statute_id; refuse silent default"
        )
    if not hasattr(fact, "basis"):
        raise TypeError(
            "SourceNormalizationFact missing basis; refuse silent default"
        )
    kind = getattr(fact, "kind_value", None)
    if kind is None:
        kind = getattr(fact, "kind", None)
        if kind is None:
            raise TypeError(
                "SourceNormalizationFact missing kind; refuse silent drop"
            )
        kind = getattr(kind, "value", kind)
    if not isinstance(kind, str) or not kind.strip():
        raise TypeError(
            "SourceNormalizationFact.kind must be a non-empty string; "
            f"got {kind!r}"
        )
    basis = fact.basis
    if basis is None:
        raise TypeError(
            "SourceNormalizationFact.basis is None; refuse silent empty"
        )
    confidence = getattr(fact, "confidence", None)
    path = getattr(fact, "path", ())
    if path is None:
        path = ()
    if not isinstance(path, (list, tuple)):
        raise TypeError(
            "SourceNormalizationFact.path must be a sequence; "
            f"got {type(path).__name__}"
        )
    return {
        "statute_id": str(fact.statute_id),
        "kind": str(kind),
        "basis": str(basis),
        "before": str(getattr(fact, "before", "")),
        "after": str(getattr(fact, "after", "")),
        "explanation": str(getattr(fact, "explanation", "")),
        "path": list(path),
        "confidence": (
            None if confidence is None else str(confidence)
        ),
    }


def _ingest_observations(ctx: StatuteContext) -> tuple[dict[str, JsonValue], ...]:
    raw = ctx.ingest_metadata.get("xml_ingest_observations")
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise TypeError(
            "xml_ingest_observations has unsupported shape "
            f"{type(raw).__name__}; refuse silent drop"
        )
    projected: list[dict[str, JsonValue]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise TypeError(
                "xml_ingest_observations["
                f"{index}] has unsupported element type "
                f"{type(item).__name__}; refuse silent filter"
            )
        projected.append(dict(item))
    return tuple(projected)


def _ingest_coverage(ctx: StatuteContext) -> dict[str, JsonValue] | None:
    raw = ctx.ingest_metadata.get("xml_ingest_coverage")
    if raw is None:
        return None
    if isinstance(raw, Mapping):
        return dict(raw)
    raise TypeError(
        "xml_ingest_coverage has unsupported shape "
        f"{type(raw).__name__}; refuse silent drop"
    )


def _base_observation_projection(obs: object) -> dict[str, JsonValue]:
    detail = getattr(obs, "detail", None)
    detail_map: dict[str, JsonValue]
    if detail is None:
        detail_map = {}
    elif isinstance(detail, Mapping):
        detail_map = {str(k): _jsonable_detail(v) for k, v in detail.items()}
    else:
        raise TypeError(
            "base_observation.detail must be a mapping; "
            f"got {type(detail).__name__}"
        )
    return {
        "kind": str(getattr(obs, "kind", "")),
        "stage": str(getattr(obs, "stage", "")),
        "detail": detail_map,
    }


def _jsonable_detail(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value  # type: ignore[return-value]
    if isinstance(value, Mapping):
        return {str(k): _jsonable_detail(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable_detail(v) for v in value]
    enum_value = getattr(value, "value", None)
    if isinstance(enum_value, (str, int, float, bool)):
        return enum_value
    raise TypeError(
        "base_observation detail value has unsupported type "
        f"{type(value).__name__}; refuse silent stringification"
    )


def _node_eid(attrs: Mapping[str, object] | None) -> str | None:
    if not attrs:
        return None
    for key in ("eId", "eid", "id"):
        value = attrs.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _collect_tree_eids(node: object) -> tuple[str, ...]:
    found: list[str] = []

    def walk(current: object) -> None:
        attrs = getattr(current, "attrs", None)
        eid = _node_eid(attrs if isinstance(attrs, Mapping) else None)
        if eid is not None:
            found.append(eid)
        children = getattr(current, "children", ()) or ()
        for child in children:
            walk(child)

    walk(node)
    return tuple(found)


def collect_source_xml_eids(raw_bytes: bytes) -> tuple[str, ...]:
    """Census eId attribute occurrences in frozen source XML (pre-IR)."""

    root = etree.fromstring(raw_bytes)
    out: list[str] = []
    for element in root.iter():
        value = element.get("eId")
        if isinstance(value, str) and value:
            out.append(value)
    return tuple(out)


def bind_expression_language_to_source(
    raw_bytes: bytes,
    *,
    claimed_language: str,
) -> str | None:
    """Return a diagnostic when claimed language disagrees with source FRBR.

    Uses the Finland source-expression-language witness. Returns None when
    the claim matches a resolved Finnish/Swedish source language.
    """

    root = etree.fromstring(raw_bytes)
    witness = source_expression_language_witness(root)
    if witness is None:
        return (
            f"claimed={claimed_language!r}; source FRBR expression language "
            "unresolved or non-unique"
        )
    if witness.language is TargetVersionLanguage.UNSPECIFIED:
        return (
            f"claimed={claimed_language!r}; source language unresolved"
        )
    if witness.language.value != claimed_language:
        return (
            f"claimed={claimed_language!r} source_frbr="
            f"{witness.attribute_value!r} canonical={witness.language.value!r}"
        )
    return None


def project_base_observations(
    ctx: StatuteContext,
) -> tuple[dict[str, JsonValue], ...]:
    """Project incumbent base_observations without silent element loss."""

    return tuple(
        _base_observation_projection(obs) for obs in ctx.base_observations
    )


def project_ingest_observations(
    ctx: StatuteContext,
) -> tuple[dict[str, JsonValue], ...]:
    """Project xml_ingest_observations without silent element loss."""

    return _ingest_observations(ctx)


def project_normalization_facts(
    ctx: StatuteContext,
) -> tuple[dict[str, JsonValue], ...]:
    """Project source_normalization_facts without silent defaults."""

    return tuple(
        _norm_fact_projection(fact) for fact in ctx.source_normalization_facts
    )


def project_ingest_coverage(
    ctx: StatuteContext,
) -> dict[str, JsonValue] | None:
    """Project xml_ingest_coverage when present."""

    return _ingest_coverage(ctx)


def adapter_source_digest() -> str:
    """SHA-256 of this capture-adapter module's source bytes."""

    return sha256_hex(Path(__file__).read_bytes())


def classify_source_eid_population(
    *,
    source_eids: tuple[str, ...],
    ir_eids: tuple[str, ...],
) -> tuple[str, ...]:
    """Named notes for source-vs-IR eId population (not IR uniqueness alone)."""

    source_counts = Counter(source_eids)
    ir_counts = Counter(ir_eids)
    notes: list[str] = [
        (
            "SOURCE_EID_CENSUS "
            f"raw_count={len(source_eids)} unique={len(source_counts)} "
            f"ir_raw_count={len(ir_eids)} ir_unique={len(ir_counts)}"
        )
    ]
    for eid, count in sorted(source_counts.items()):
        if count > 1:
            notes.append(
                f"DUPLICATE_SOURCE_EID raw_count={count} {eid!r} "
                "withheld_from_exact_anchor"
            )
        if eid not in ir_counts:
            notes.append(f"SOURCE_ONLY_EID unmatched {eid!r}")
        elif ir_counts[eid] != count:
            notes.append(
                "INCONSISTENT_SOURCE_IR_EID_MULTIPLICITY "
                f"{eid!r} source={count} ir={ir_counts[eid]}"
            )
    for eid in sorted(set(ir_counts) - set(source_counts)):
        notes.append(f"IR_ONLY_EID unmatched {eid!r}")
    return tuple(notes)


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
    adapter_digest = adapter_source_digest()
    execution_receipt: dict[str, JsonValue] = {
        "transparent_cache_only": True,
        "corpus_readonly": True,
        "full_prepare_replay_plan": False,
        "compiled_timeline_seeds": False,
        "checked_finland_base_origin": False,
        "original_enactment_proved": False,
        "lawvm_transparent_cache_only_env": cache_only,
        "artifact_digest_recipe": ARTIFACT_DIGEST_RECIPE,
        "artifact_digest_recipe_compat": ARTIFACT_DIGEST_RECIPE_COMPAT,
        "capture_adapter_module": CAPTURE_ADAPTER_MODULE,
        "capture_adapter_source_digest": adapter_digest,
        "capture_run_code_commit": commit,
        "incumbent_entrypoint_pin_note": (
            "Incumbent construction uses StatuteContext.from_xml and "
            "_timeline_base_seed_rows; capture_adapter_source_digest binds "
            "this adapter module's bytes. code_commit / "
            "capture_run_code_commit are a supplied bank-reproduction pin, "
            "not a claim that those entrypoints equal that commit tip"
        ),
        "capture_run_identity": request_identity,
        "precommit_record_reference": precommit_ref,
        "retained_source_bytes_binding": (
            "observed_content_digest binds the bytes read for this capture; "
            "source_basis.locator retains the store member claim when present; "
            "archive member bytes are not separately re-emitted in the envelope"
        ),
    }

    manifest = FrozenInputManifest(
        purpose=(
            "independent_predecessor_old_base_ir_and_static_seed_rows"
        ),
        work_id=work_id,
        expected_content_digest=expected_digest,
        expression_language=expression_language,
        expression_role_premise=EXPRESSION_ROLE_PREMISE,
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

    try:
        store = get_corpus_store(readonly=True)
    except Exception as exc:  # noqa: BLE001 — named phase failure
        snippet = f"{type(exc).__name__}: {exc}"[:400]
        phases.append(
            CapturePhaseResult(
                phase="open_corpus_store",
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
            basis=SourceBasisRecord(
                basis_kind=SourceBasisKind.SUPPLIED_EXACT_SOURCE,
                work_id=work_id,
                claimed_revision_id=revision_alias,
                revision_label_origin=REVISION_LABEL_ORIGIN,
                expected_content_digest=expected_digest,
                observed_content_digest=None,
                read_owner=ENTRYPOINT_READ_STAGED,
                read_disposition="corpus_store_open_failed",
                provider_profile_id=None,
                source_role_observed=None,
                locator=None,
                source_lane=None,
                bytes_retained=False,
                missing_selection_obligations=(
                    "no_maintained_base_use_binding_for_this_work",
                    "capture_uses_supplied_exact_source_request_only",
                ),
            ),
            unavailable_reason=snippet,
        )
    phases.append(
        CapturePhaseResult(
            phase="open_corpus_store",
            disposition=CapturePhaseDisposition.COMPLETE,
            detail=f"{ENTRYPOINT_CORPUS_STORE}(readonly=True)",
        )
    )

    try:
        staged = store.read_source_staged(work_id)
    except Exception as exc:  # noqa: BLE001 — named phase failure
        snippet = f"{type(exc).__name__}: {exc}"[:400]
        phases.append(
            CapturePhaseResult(
                phase="read_source_staged",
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
            basis=SourceBasisRecord(
                basis_kind=SourceBasisKind.SUPPLIED_EXACT_SOURCE,
                work_id=work_id,
                claimed_revision_id=revision_alias,
                revision_label_origin=REVISION_LABEL_ORIGIN,
                expected_content_digest=expected_digest,
                observed_content_digest=None,
                read_owner=ENTRYPOINT_READ_STAGED,
                read_disposition="read_source_staged_raised",
                provider_profile_id=None,
                source_role_observed=None,
                locator=None,
                source_lane=None,
                bytes_retained=False,
                missing_selection_obligations=(
                    "no_maintained_base_use_binding_for_this_work",
                    "capture_uses_supplied_exact_source_request_only",
                ),
            ),
            unavailable_reason=snippet,
        )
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
                revision_label_origin=REVISION_LABEL_ORIGIN,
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
    language_mismatch = bind_expression_language_to_source(
        raw_bytes,
        claimed_language=expression_language,
    )
    if language_mismatch is not None:
        phases.append(
            CapturePhaseResult(
                phase="read_source_staged",
                disposition=CapturePhaseDisposition.MISMATCHED,
                detail="expression_language_source_mismatch",
                diagnostic_snippet=language_mismatch[:400],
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
            basis=SourceBasisRecord(
                basis_kind=SourceBasisKind.SUPPLIED_EXACT_SOURCE,
                work_id=work_id,
                claimed_revision_id=revision_alias,
                revision_label_origin=REVISION_LABEL_ORIGIN,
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
            ),
            unavailable_reason=(
                "expression_language does not match frozen source FRBR language"
            ),
        )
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
        revision_label_origin=REVISION_LABEL_ORIGIN,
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

    try:
        normalization_facts = project_normalization_facts(ctx)
        ingest_observations = project_ingest_observations(ctx)
        ingest_coverage = project_ingest_coverage(ctx)
        base_observations = project_base_observations(ctx)
    except (TypeError, ValueError) as exc:
        snippet = f"{type(exc).__name__}: {exc}"[:400]
        phases.append(
            CapturePhaseResult(
                phase="retain_base_ir_jsonable",
                disposition=CapturePhaseDisposition.FAILED,
                detail="retained_base_evidence_projection_failed",
                diagnostic_snippet=snippet,
            )
        )
        # Retain the IR payload that was already constructed; refuse to invent
        # evidence rows after projection failure.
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
            normalization_facts=(),
            ingest_observations=(),
            ingest_coverage=None,
            base_observations=(),
            source_input_digest=observed_digest,
            unavailable_reason=snippet,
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
            base_product=base_product,
        )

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
        normalization_facts=normalization_facts,
        ingest_observations=ingest_observations,
        ingest_coverage=ingest_coverage,
        base_observations=base_observations,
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
    try:
        seed_rows_raw = _timeline_base_seed_rows(statute, label_norm=None)
        seed_nodes = _iter_timeline_base_seed_nodes(statute)
    except Exception as exc:  # noqa: BLE001 — named phase + retain base
        snippet = f"{type(exc).__name__}: {exc}"[:400]
        phases.append(
            CapturePhaseResult(
                phase="enumerate_static_seed_rows",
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
            base_product=base_product,
        )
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

    source_eids = collect_source_xml_eids(raw_bytes)
    ir_eids = _collect_tree_eids(ctx.base_ir)
    source_eid_counts = Counter(source_eids)
    unmatched_notes = list(
        classify_source_eid_population(
            source_eids=source_eids,
            ir_eids=ir_eids,
        )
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
        source_eid = _node_eid(node.attrs)
        # Old-walk address/node evidence is always retained. Exact source
        # correspondence requires a unique eId in the pre-IR source census.
        if source_eid is None:
            status = CorrespondenceStatus.UNRESOLVED_MAPPING
            detail = (
                "old_walk_address_node_retained;"
                "source_eid_missing_exact_correspondence_withheld"
            )
        elif source_eid_counts.get(source_eid, 0) != 1:
            status = CorrespondenceStatus.UNRESOLVED_MAPPING
            detail = (
                "old_walk_address_node_retained;"
                f"duplicate_or_missing_source_eid={source_eid!r} "
                f"source_count={source_eid_counts.get(source_eid, 0)};"
                "exact_anchor_refused"
            )
        else:
            status = CorrespondenceStatus.EXACT_ANCHOR
            detail = (
                "checked_unique_source_xml_eid_to_old_walk_node;"
                "not_ir_uniqueness_alone;"
                "not_label_or_text_selector"
            )
        anchors.append(
            SourceToOldAnchor(
                seed_row_index=index,
                address_projection=row.get("address"),
                content_root=str(content_root),
                identity_root=identity_root,
                node_kind=kind_value,
                node_label=node.label,
                source_eid=source_eid,
                anchor_status=status,
                detail=detail,
            )
        )

    try:
        vector_digest = seed_vector_digest(seed_rows)
    except RootError as exc:
        # Duplicate or otherwise invalid seed vector: retain base, name the
        # failure. Do not silently deduplicate or relax substrate root rules.
        snippet = f"{type(exc).__name__}: {exc}"[:400]
        phases.append(
            CapturePhaseResult(
                phase="enumerate_static_seed_rows",
                disposition=CapturePhaseDisposition.FAILED,
                detail="seed_vector_digest_root_error",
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
            base_product=base_product,
        )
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
        unmatched_source_notes=tuple(unmatched_notes),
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
            base_observations=(),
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
