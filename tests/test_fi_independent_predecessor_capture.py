"""Independent predecessor capture reader + READY linkage falsifiers.

BANK evidence only. Does not mint CheckedFinlandBaseOrigin, clear 4a, or claim
full ``prepare_replay_plan`` production capture.
"""

import copy
import json
import os
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from lawvm.core.ir import IRNode, IRNodeKind
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.finland.independent_predecessor_capture import io as capture_io
from lawvm.finland.independent_predecessor_capture import validate as capture_validation
from lawvm.finland.independent_predecessor_capture import (
    CAPTURE_PROFILE_ID,
    CAPTURE_WORK_IDS,
    CONTROL_WORK_IDS,
    PRIMARY_WORK_ID,
    REPLICATION_WORK_ID,
    SCHEMA_ID,
    AssessedSourceHorizon,
    CaptureOverallDisposition,
    CapturePhaseDisposition,
    CapturePhaseResult,
    CorrespondenceStatus,
    HorizonEvidenceKind,
    IndependentPredecessorCapture,
    PayloadDiffClass,
    SeedDateState,
    SeedProductKind,
    SourceBasisKind,
    assert_valid_capture,
    banked_path,
    capture_from_jsonable,
    capture_native_xml_static_seed,
    capture_to_jsonable,
    compare_capture_base_to_payload,
    compare_ir_payloads_field_level,
    compute_artifact_digest,
    read_banked_capture,
    read_capture,
    reseal_after_product_tamper_still_fails,
    scoped_comparison_is_clear,
    swap_work_products_breaks_linkage,
    validate_independent_predecessor_capture,
)
from lawvm.finland.independent_predecessor_capture.project import (
    base_payload_digest,
    seed_vector_digest,
)
from lawvm.finland.independent_predecessor_capture.validate import (
    full_payload_differs_when_text_hash_stable,
)


def _require_cache_only() -> None:
    assert os.environ.get("LAWVM_TRANSPARENT_CACHE_ONLY", "1") == "1"


@contextmanager
def _read_capture_from_wire(capture_obj: IndependentPredecessorCapture):
    """Drive ``read_capture(validate=True)`` over an in-memory sealed wire."""

    sealed = replace(
        capture_obj,
        artifact_digest=compute_artifact_digest(capture_obj),
    )
    wire = json.dumps(
        capture_to_jsonable(sealed),
        ensure_ascii=False,
        separators=(",", ":"),
    ) + "\n"
    with patch.object(Path, "read_text", return_value=wire):
        yield Path("/unused-in-memory-capture.json")


def _reader_rejects(
    mutate: Callable[
        [IndependentPredecessorCapture, IndependentPredecessorCapture],
        IndependentPredecessorCapture,
    ],
) -> set[str]:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    replica = read_banked_capture(REPLICATION_WORK_ID)
    candidate = mutate(primary, replica)
    with _read_capture_from_wire(candidate) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    message = str(exc.value)
    # Codes appear as ``code@path`` in assert_valid_capture rendering.
    codes: set[str] = set()
    for part in message.split(";"):
        token = part.strip().split("@", 1)[0]
        if token.startswith("capture validation failed: "):
            token = token[len("capture validation failed: ") :]
        if token:
            codes.add(token)
    return codes



def _store_archive(store: object) -> Any:
    """CorpusStore keeps the archive owner on a private attribute."""

    return cast(Any, store)._archive


def _archive_with_member_bytes(real_archive: object, data: bytes) -> object:
    """Honest synthetic custody: same archive/entry, digest matching retained bytes."""

    from hashlib import sha256

    digest = sha256(data).hexdigest()

    class _Span:
        def __init__(self, real: object) -> None:
            self.digest = digest
            self.last_metadata = getattr(real, "last_metadata", None)
            self.locator = getattr(real, "locator", None)

    class _Archive:
        def __init__(self, real: object) -> None:
            self._real = real
            self._db_path = getattr(real, "_db_path", None)

        def __enter__(self):
            return self

        def __exit__(self, *_exc: object) -> None:
            pass

        def read(self, member_digest: str) -> bytes | None:
            return data if member_digest == digest else None

        def resolve(self, locator: str) -> object:
            resolved = cast(Any, self._real).resolve(locator)
            if resolved is None:
                return None
            return _Span(resolved)

    return _Archive(real_archive)


def test_banked_primary_and_replication_load_and_validate() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    replica = read_banked_capture(REPLICATION_WORK_ID)
    assert primary.schema == SCHEMA_ID
    assert primary.capture_profile == CAPTURE_PROFILE_ID
    assert primary.emission == "BANK"
    assert primary.serving is False
    assert primary.replay_authorized is False
    assert primary.checked_origin == "NOT_MINTED"
    assert primary.four_a == "NOT_CLEARED"
    assert primary.accounting.overall_disposition is CaptureOverallDisposition.COMPLETE
    assert replica.accounting.overall_disposition is CaptureOverallDisposition.COMPLETE
    assert primary.old_base_product.payload is not None
    assert replica.old_base_product.payload is not None
    assert primary.old_seed_product.kind is SeedProductKind.STATIC_POPULATION
    assert primary.old_seed_product.row_count == len(primary.old_seed_product.rows)
    assert primary.old_seed_product.row_count > 0
    assert replica.old_seed_product.row_count > 0
    assert primary.artifact_digest != replica.artifact_digest
    assert (
        primary.horizon_assessment.assessed_label
        is AssessedSourceHorizon.UNRESOLVED
    )
    assert (
        primary.horizon_assessment.evidence_kind
        is HorizonEvidenceKind.DIGEST_READ_BINDING_ONLY
    )
    assert primary.old_seed_product.effective_seed_date is (
        SeedDateState.NOT_COMPUTED_BY_PROFILE
    )
    assert primary.execution_receipt["full_prepare_replay_plan"] is False
    assert isinstance(primary.old_base_product.base_observations, tuple)


def test_banked_controls_retained_under_same_profile() -> None:
    for work_id in CONTROL_WORK_IDS:
        path = banked_path(work_id)
        assert path.is_file(), work_id
        capture = read_banked_capture(work_id)
        assert capture.capture_profile == CAPTURE_PROFILE_ID
        assert capture.work_id == work_id
        assert (
            capture.horizon_assessment.assessed_label
            is AssessedSourceHorizon.UNRESOLVED
        )
        if work_id == "1990/1295":
            notes = capture.correspondence.old_only_or_outside_scope_notes
            assert any("bss_full_work_withheld" in note for note in notes)
            assert any("1997_29" in note for note in notes)
        if work_id == "2002/1248":
            assert len(capture.old_base_product.base_observations) >= 3


@pytest.mark.parametrize("entry_point", ("wire", "typed"))
def test_capture_refuses_resealed_unknown_schema_before_custody_io(
    entry_point: str,
    tmp_path: Path,
) -> None:
    original = read_banked_capture(PRIMARY_WORK_ID, validate=False)
    schema = "fi.independent_predecessor_capture.internal.v99"
    changed = replace(original, schema=schema)
    resealed = replace(changed, artifact_digest=compute_artifact_digest(changed))

    unexpected_io = AssertionError("unsupported schema reached custody I/O")
    with (
        patch.object(
            capture_validation, "bind_precommit_record_digest", side_effect=unexpected_io
        ),
        patch.object(
            capture_validation, "verify_retained_byte_custody", side_effect=unexpected_io
        ),
    ):
        if entry_point == "wire":
            path = capture_io.write_capture(
                resealed, tmp_path / "unknown-schema.json", validate=False
            )
            with patch.object(
                capture_io,
                "assert_valid_capture",
                side_effect=AssertionError("unsupported schema decoded into a capture"),
            ):
                with pytest.raises(ValueError, match="schema_mismatch") as refusal:
                    read_capture(path)
            assert schema in str(refusal.value)
        else:
            violations = validate_independent_predecessor_capture(resealed)
            assert [(v.code, v.path, v.detail) for v in violations] == [
                ("schema_mismatch", "schema", schema),
            ]


def test_swap_raw_products_between_natives_breaks_linkage() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    replica = read_banked_capture(REPLICATION_WORK_ID)
    violations = swap_work_products_breaks_linkage(primary, replica)
    codes = {v.code for v in violations}
    assert any(
        code
        in {
            "seed_base_unlink",
            "base_source_digest_unlink",
            "seed_statute_unlink",
            "complete_digest_mismatch",
            "anchor_content_unlink",
            "correspondence_count_mismatch",
            "seed_population_count_mismatch",
            "seed_population_row_mismatch",
            "frozen_source_payload_mismatch",
        }
        for code in codes
    )


def test_reseal_cannot_hide_attr_tamper() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    violations = reseal_after_product_tamper_still_fails(primary)
    codes = {v.code for v in violations}
    assert "base_payload_digest_mismatch" in codes


def test_full_value_detects_attr_change_when_text_hash_stable() -> None:
    """Falsifier: attrs change with stable rendered-text hash still differs fully."""

    node = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Sama teksti.",
        attrs={"eId": "sec_1", "note": "a"},
        children=(),
    )
    mutated = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Sama teksti.",
        attrs={"eId": "sec_1", "note": "b"},
        children=(),
    )
    left = node.to_jsonable_dict()
    right = mutated.to_jsonable_dict()
    assert left != right
    assert irnode_content_hash(node) == irnode_content_hash(mutated)
    assert full_payload_differs_when_text_hash_stable(
        left,
        right,
        original_text_hash=irnode_content_hash(node),
        mutated_text_hash=irnode_content_hash(mutated),
    )
    assert base_payload_digest(left) != base_payload_digest(right)
    comparison = compare_ir_payloads_field_level(left, right)
    assert not comparison.equal
    assert PayloadDiffClass.ATTR_DIFFERENCE in {
        r.classification for r in comparison.records
    }


def test_seed_row_removal_breaks_conservation() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    assert primary.old_seed_product.rows
    shortened = replace(
        primary.old_seed_product,
        rows=primary.old_seed_product.rows[:-1],
        row_identity_roots=primary.old_seed_product.row_identity_roots[:-1],
        row_count=primary.old_seed_product.row_count,
        vector_digest=primary.old_seed_product.vector_digest,
    )
    tampered = replace(primary, old_seed_product=shortened)
    tampered = replace(tampered, artifact_digest=compute_artifact_digest(tampered))
    codes = {v.code for v in validate_independent_predecessor_capture(tampered)}
    assert "seed_count_mismatch" in codes or "seed_vector_digest_mismatch" in codes


def test_duplicate_seed_row_breaks_vector_or_identity() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    rows = primary.old_seed_product.rows
    roots = primary.old_seed_product.row_identity_roots
    assert len(rows) >= 2
    duplicated = replace(
        primary.old_seed_product,
        rows=rows + (rows[0],),
        row_identity_roots=roots + (roots[0],),
        row_count=len(rows) + 1,
        vector_digest=primary.old_seed_product.vector_digest,
    )
    tampered = replace(primary, old_seed_product=duplicated)
    tampered = replace(tampered, artifact_digest=compute_artifact_digest(tampered))
    violations = validate_independent_predecessor_capture(tampered)
    assert violations
    assert any(
        v.code
        in {
            "seed_vector_digest_mismatch",
            "correspondence_count_mismatch",
            "seed_row_identity_mismatch",
            "seed_population_count_mismatch",
        }
        for v in violations
    )


def test_horizon_overclaim_from_digest_binding_refused() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    overclaimed = replace(
        primary.horizon_assessment,
        assessed_label=AssessedSourceHorizon.ORIGINAL_ENACTMENT,
        evidence_kind=HorizonEvidenceKind.DIGEST_READ_BINDING_ONLY,
    )
    tampered = replace(primary, horizon_assessment=overclaimed)
    tampered = replace(tampered, artifact_digest=compute_artifact_digest(tampered))
    codes = {v.code for v in validate_independent_predecessor_capture(tampered)}
    assert (
        "horizon_overclaim" in codes or "horizon_positive_unsupported" in codes
    )


def test_full_preparation_claim_refused() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    receipt = dict(primary.execution_receipt)
    receipt["full_prepare_replay_plan"] = True
    tampered = replace(primary, execution_receipt=receipt)
    tampered = replace(tampered, artifact_digest=compute_artifact_digest(tampered))
    codes = {v.code for v in validate_independent_predecessor_capture(tampered)}
    assert "forbidden_profile_claim" in codes


def test_capture_does_not_import_enactment_genesis_producers() -> None:
    package_root = Path(
        "src/lawvm/finland/independent_predecessor_capture"
    )
    forbidden_imports = (
        "lawvm.finland.enactment_genesis",
        "lawvm.finland.replay_pipeline",
        "member_observation_fingerprint",
        "_matching_predecessors",
    )
    for path in package_root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if not (
                stripped.startswith("import ")
                or stripped.startswith("from ")
            ):
                continue
            for token in forbidden_imports:
                assert token not in stripped, (
                    f"{path} imports forbidden surface {token}: {stripped}"
                )


def test_live_capture_matches_banked_primary_under_cache_only() -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    live = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert_valid_capture(live)
    assert live.old_base_product.payload_digest == banked.old_base_product.payload_digest
    assert live.old_seed_product.vector_digest == banked.old_seed_product.vector_digest
    assert live.artifact_digest == banked.artifact_digest


def test_banked_member_reopens_from_outside_the_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    capture = read_banked_capture(PRIMARY_WORK_ID)
    custody = capture.source_basis.retained_byte_custody
    assert custody is not None
    assert custody.archive_path == "data/finlex.farchive"
    monkeypatch.chdir(tmp_path)
    reread = read_banked_capture(PRIMARY_WORK_ID)
    assert reread.artifact_digest == capture.artifact_digest


def test_custody_reader_checks_bytes_in_its_named_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3
    from farchive import Farchive
    from lawvm.corpus_store import resolve_data_path

    capture = read_banked_capture(PRIMARY_WORK_ID)
    custody = capture.source_basis.retained_byte_custody
    assert custody is not None
    genuine = resolve_data_path("finlex.farchive")
    with Farchive(genuine, readonly=True) as archive:
        raw = archive.read(custody.member_content_digest)
    assert raw is not None
    alternate = tmp_path / "data" / "finlex.farchive"
    alternate.parent.mkdir()
    with Farchive(alternate) as archive:
        archive.store(custody.member_locator, raw, metadata={"entry_name": custody.archive_entry_name})
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(genuine))
    assert read_banked_capture(PRIMARY_WORK_ID).old_seed_product == capture.old_seed_product
    with sqlite3.connect(alternate) as db:
        db.execute("UPDATE blob SET codec='raw', payload=?, stored_self_size=? WHERE digest=?",
                   (raw + b"x", len(raw) + 1, custody.member_content_digest))
    with pytest.raises(AssertionError, match="custody_member_content_digest_mismatch"):
        read_banked_capture(PRIMARY_WORK_ID)


def test_missing_work_retains_named_phase_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"

    from lawvm.core.source_read_result import (
        SourceReadDisposition,
        SourceReadResult,
    )
    from lawvm.finland.independent_predecessor_capture.project import sha256_hex

    # Recoverable synthetic precommit record (digest distinct from native pin).
    precommit_rel = 'tests/data/synthetic_capture_precommit_rework5.md'
    precommit_path = Path.cwd() / precommit_rel
    precommit_path.parent.mkdir(parents=True, exist_ok=True)
    precommit_path.write_text(
        "synthetic precommit record for missing-work capture falsifier\n",
        encoding="utf-8",
    )
    precommit_digest = sha256_hex(precommit_path.read_bytes())

    class _FakeStore:
        def read_source_staged(self, sid: str) -> SourceReadResult:
            assert sid == "2099/1"
            return SourceReadResult.unavailable_for(
                request_id=sid,
                disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
                reason="synthetic missing source for capture falsifier",
                provider_profile_id="test.fake",
                producer_id="test.fake.store",
                producer_revision="test.fake.v0",
            )

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _FakeStore(),
    )
    monkeypatch.setitem(
        __import__(
            "lawvm.finland.independent_predecessor_capture.constants",
            fromlist=["PRECOMMITTED_NATIVE_DIGESTS"],
        ).PRECOMMITTED_NATIVE_DIGESTS,
        "2099/1",
        "0" * 64,
    )
    monkeypatch.setitem(
        __import__(
            "lawvm.finland.independent_predecessor_capture.constants",
            fromlist=["DIGEST_PRECOMMIT_REF"],
        ).DIGEST_PRECOMMIT_REF,
        "2099/1",
        precommit_rel,
    )
    monkeypatch.setitem(
        __import__(
            "lawvm.finland.independent_predecessor_capture.constants",
            fromlist=["PRECOMMIT_RECORD_DIGESTS"],
        ).PRECOMMIT_RECORD_DIGESTS,
        precommit_rel,
        precommit_digest,
    )
    capture = capture_native_xml_static_seed(
        "2099/1",
        code_commit="test",
        dependency_lockfile_identity="test",
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.MISSING
    assert capture.old_base_product.kind == "unavailable"
    assert capture.old_seed_product.kind is SeedProductKind.UNAVAILABLE
    phase_names = {p.phase for p in capture.accounting.phase_results}
    assert "read_source_staged" in phase_names
    assert capture.frozen_input_manifest.precommit_digest == precommit_digest
    assert_valid_capture(capture, bind_frozen_source=False)


def test_round_trip_json_projection_stable() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    again = capture_from_jsonable(capture_to_jsonable(primary))
    assert capture_to_jsonable(again) == capture_to_jsonable(primary)


def test_all_declared_works_banked() -> None:
    for work_id in CAPTURE_WORK_IDS:
        assert banked_path(work_id).is_file()


def test_child_order_change_changes_payload_digest() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    payload = primary.old_base_product.payload
    assert payload is not None
    mutated = copy.deepcopy(payload)
    children = mutated.get("children")
    if not isinstance(children, list) or len(children) < 2:
        pytest.skip("primary payload lacks reorderable children")
    mutated["children"] = list(reversed(children))
    assert mutated != payload
    assert base_payload_digest(mutated) != primary.old_base_product.payload_digest


def test_reader_rejects_revision_swap_after_outer_reseal() -> None:
    codes = _reader_rejects(
        lambda p, r: replace(
            p,
            frozen_input_manifest=replace(
                p.frozen_input_manifest,
                revision_alias=r.frozen_input_manifest.revision_alias,
            ),
            source_basis=replace(
                p.source_basis,
                claimed_revision_id=r.source_basis.claimed_revision_id,
            ),
        )
    )
    assert (
        "revision_alias_mismatch" in codes
        or "claimed_revision_mismatch" in codes
    )


def test_reader_rejects_expression_language_swap_after_outer_reseal() -> None:
    codes = _reader_rejects(lambda p, _r: replace(p, expression_language="sv"))
    assert "expression_language_unlink" in codes


def test_reader_rejects_role_premise_swap_after_outer_reseal() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            frozen_input_manifest=replace(
                p.frozen_input_manifest,
                expression_role_premise="consolidated_oracle_xml",
            ),
        )
    )
    assert "expression_role_premise_mismatch" in codes


def test_reader_rejects_invented_reviewed_horizon_after_outer_reseal() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            horizon_assessment=replace(
                p.horizon_assessment,
                assessed_label=AssessedSourceHorizon.ORIGINAL_ENACTMENT,
                evidence_kind=HorizonEvidenceKind.REVIEWED_SOURCE_REGIME_HORIZON,
                evidence_refs=(),
            ),
        )
    )
    assert (
        "horizon_positive_unsupported" in codes
        or "horizon_evidence_refs_missing" in codes
        or "horizon_reviewed_without_profile_proof" in codes
    )


def test_reader_rejects_wrong_invocation_after_outer_reseal() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            invocation=replace(
                p.invocation,
                from_xml_entrypoint=(
                    "finland/replay_pipeline.py::prepare_replay_plan"
                ),
                seed_label_normalization="invented_norm",
            ),
        )
    )
    assert "invocation_profile_mismatch" in codes


def test_reader_rejects_empty_phase_results_after_outer_reseal() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            accounting=replace(p.accounting, phase_results=()),
        )
    )
    assert (
        "phase_results_empty" in codes
        or "required_phase_missing" in codes
    )


def test_reader_rejects_cleared_exact_anchor_source_fields() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            correspondence=replace(
                p.correspondence,
                anchors=tuple(
                    replace(
                        a,
                        source_eid=None,
                        node_kind=None,
                        node_label=None,
                        address_projection=None,
                    )
                    for a in p.correspondence.anchors
                ),
            ),
        )
    )
    assert "exact_anchor_missing_source_fields" in codes


def test_reader_rejects_missing_seed_row_with_consistent_bookkeeping() -> None:
    def mutate(
        p: IndependentPredecessorCapture,
        _r: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        rows = p.old_seed_product.rows[:-1]
        roots = p.old_seed_product.row_identity_roots[:-1]
        anchors = p.correspondence.anchors[:-1]
        seed = replace(
            p.old_seed_product,
            rows=rows,
            row_identity_roots=roots,
            row_count=len(rows),
            vector_digest=seed_vector_digest(rows),
        )
        return replace(
            p,
            old_seed_product=seed,
            correspondence=replace(p.correspondence, anchors=anchors),
        )

    codes = _reader_rejects(mutate)
    assert "seed_population_count_mismatch" in codes


def test_reader_rejects_base_attr_change_with_consistent_bookkeeping() -> None:
    def mutate(
        p: IndependentPredecessorCapture,
        _r: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        assert p.old_base_product.payload is not None
        payload = dict(p.old_base_product.payload)
        attrs = dict(payload.get("attrs") or {})
        attrs["__probe__"] = "1"
        payload["attrs"] = attrs
        dig = base_payload_digest(payload)
        base = replace(
            p.old_base_product,
            payload=payload,
            payload_digest=dig,
        )
        seed = replace(
            p.old_seed_product,
            linked_base_payload_digest=dig,
        )
        return replace(p, old_base_product=base, old_seed_product=seed)

    codes = _reader_rejects(mutate)
    assert "frozen_source_payload_mismatch" in codes


def test_reader_rejects_unknown_wire_field_without_reseal() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    body = capture_to_jsonable(primary)
    body["unowned_failure"] = "x"
    wire = json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n"
    with patch.object(Path, "read_text", return_value=wire):
        with pytest.raises(ValueError, match="unknown fields"):
            read_capture(Path("/unused.json"), validate=True)


def test_short_root_vector_returns_violation_not_index_error() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    short = replace(
        primary.old_seed_product,
        row_identity_roots=primary.old_seed_product.row_identity_roots[:-1],
    )
    cand = replace(primary, old_seed_product=short)
    cand = replace(cand, artifact_digest=compute_artifact_digest(cand))
    violations = validate_independent_predecessor_capture(
        cand,
        bind_frozen_source=False,
    )
    codes = {v.code for v in violations}
    assert "seed_root_count_mismatch" in codes


def test_duplicate_source_eid_refuses_exact_anchor_at_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    from dataclasses import replace as dc_replace

    from lawvm.corpus_store import get_corpus_store
    from lawvm.core.source_read_result import SourceReadProduced

    store = get_corpus_store(readonly=True)
    staged = store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(staged.value, SourceReadProduced)
    raw = staged.value.data
    # Duplicate sec_2 eId onto sec_1 occurrence if present; else inject.
    text = raw.decode("utf-8")
    if 'eId="sec_2"' in text and text.count('eId="sec_2"') == 1:
        synthetic = text.replace('eId="sec_1"', 'eId="sec_2"', 1).encode("utf-8")
    else:
        pytest.skip("primary XML lacks unique sec_1/sec_2 eIds for duplicate probe")
    synthetic_result = dc_replace(
        staged,
        value=SourceReadProduced(data=synthetic),
    )

    from lawvm.finland.independent_predecessor_capture.project import sha256_hex

    digest = sha256_hex(synthetic)

    class _Store:
        _archive = _archive_with_member_bytes(_store_archive(store), synthetic)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return synthetic_result

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    monkeypatch.setitem(
        __import__(
            "lawvm.finland.independent_predecessor_capture.constants",
            fromlist=["PRECOMMITTED_NATIVE_DIGESTS"],
        ).PRECOMMITTED_NATIVE_DIGESTS,
        PRIMARY_WORK_ID,
        digest,
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.COMPLETE
    assert any(
        "DUPLICATE_SOURCE_EID" in note
        for note in capture.correspondence.unmatched_source_notes
    )
    duplicate_exact = [
        a
        for a in capture.correspondence.anchors
        if a.source_eid == "sec_2"
        and a.anchor_status is CorrespondenceStatus.EXACT_ANCHOR
    ]
    assert duplicate_exact == []
    unresolved = [
        a
        for a in capture.correspondence.anchors
        if a.source_eid == "sec_2"
        and a.anchor_status is CorrespondenceStatus.UNRESOLVED_MAPPING
    ]
    assert unresolved


def test_comparison_consumer_flags_attr_drift_on_primary() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    payload = primary.old_base_product.payload
    assert payload is not None
    mutated = copy.deepcopy(payload)
    attrs = dict(mutated.get("attrs") or {})
    attrs["__compare_probe__"] = "1"
    mutated["attrs"] = attrs
    comparison = compare_capture_base_to_payload(primary, mutated)
    assert not comparison.equal
    assert PayloadDiffClass.ATTR_DIFFERENCE in {
        r.classification for r in comparison.records
    }
    assert not scoped_comparison_is_clear(comparison)


def test_comparison_consumer_blocks_extra_child_and_order() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    payload = primary.old_base_product.payload
    assert payload is not None
    mutated = copy.deepcopy(payload)
    children = mutated.get("children")
    assert isinstance(children, list) and children
    extra = {
        "kind": "CONTENT",
        "label": None,
        "text": "UNCLASSIFIED EXTRA CONTENT",
        "attrs": {},
        "children": [],
    }
    mutated["children"] = list(children) + [extra]
    comparison = compare_capture_base_to_payload(primary, mutated)
    assert not scoped_comparison_is_clear(comparison)
    assert PayloadDiffClass.MULTIPLICITY_DIFFERENCE in {
        r.classification for r in comparison.records
    }

    reordered = copy.deepcopy(payload)
    kids = reordered.get("children")
    if not isinstance(kids, list) or len(kids) < 2:
        pytest.skip("primary lacks reorderable children")
    reordered["children"] = list(reversed(kids))
    order_cmp = compare_capture_base_to_payload(primary, reordered)
    assert not scoped_comparison_is_clear(order_cmp)


def test_reader_rejects_language_sv_with_finnish_source() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            expression_language="sv",
            frozen_input_manifest=replace(
                p.frozen_input_manifest,
                expression_language="sv",
            ),
        )
    )
    assert "expression_language_source_mismatch" in codes


def test_reader_rejects_maintained_selected_without_proof() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            source_basis=replace(
                p.source_basis,
                basis_kind=SourceBasisKind.MAINTAINED_SELECTED_SOURCE,
                missing_selection_obligations=(),
            ),
        )
    )
    assert "maintained_selection_without_proof" in codes


def test_reader_rejects_invented_invocation_metadata() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            invocation=replace(
                p.invocation,
                metadata={"unperformed_input": "invented"},
            ),
        )
    )
    assert "invocation_metadata_unsupported" in codes


def test_reader_rejects_cleared_exclusions_with_phase_rows() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            invocation=replace(
                p.invocation,
                declared_exclusions=(),
                not_invoked_stages=(),
            ),
        )
    )
    assert (
        "invocation_exclusions_mismatch" in codes
        or "invocation_not_invoked_mismatch" in codes
        or "declared_exclusion_phase_missing" in codes
    )


def test_reader_rejects_failed_phase_under_complete() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            accounting=replace(
                p.accounting,
                phase_results=p.accounting.phase_results
                + (
                    CapturePhaseResult(
                        phase="synthetic_extra_phase",
                        disposition=CapturePhaseDisposition.FAILED,
                        detail="probe",
                    ),
                ),
            ),
        )
    )
    assert "complete_with_failed_phase" in codes


def test_reader_rejects_duplicate_phase_rows() -> None:
    first = None
    for phase in read_banked_capture(PRIMARY_WORK_ID).accounting.phase_results:
        if phase.phase == "open_corpus_store":
            first = phase
            break
    assert first is not None

    def mutate(
        p: IndependentPredecessorCapture,
        _r: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        failed_dup = CapturePhaseResult(
            phase="open_corpus_store",
            disposition=CapturePhaseDisposition.FAILED,
            detail="duplicate_probe",
        )
        return replace(
            p,
            accounting=replace(
                p.accounting,
                phase_results=(failed_dup, *p.accounting.phase_results),
            ),
        )

    codes = _reader_rejects(mutate)
    assert (
        "duplicate_phase_row" in codes
        or "complete_with_failed_phase" in codes
        or "conflicting_phase_disposition" in codes
    )


def test_reader_rejects_mismatched_disposition_seed_omission_bypass() -> None:
    def mutate(
        p: IndependentPredecessorCapture,
        _r: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        rows = p.old_seed_product.rows[:-1]
        roots = p.old_seed_product.row_identity_roots[:-1]
        anchors = p.correspondence.anchors[:-1]
        seed = replace(
            p.old_seed_product,
            rows=rows,
            row_identity_roots=roots,
            row_count=len(rows),
            vector_digest=seed_vector_digest(rows),
        )
        return replace(
            p,
            old_seed_product=seed,
            correspondence=replace(p.correspondence, anchors=anchors),
            accounting=replace(
                p.accounting,
                overall_disposition=CaptureOverallDisposition.MISMATCHED,
            ),
        )

    codes = _reader_rejects(mutate)
    assert "seed_population_count_mismatch" in codes


def test_reader_rejects_mismatched_disposition_attr_mutation_bypass() -> None:
    def mutate(
        p: IndependentPredecessorCapture,
        _r: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        assert p.old_base_product.payload is not None
        payload = dict(p.old_base_product.payload)
        attrs = dict(payload.get("attrs") or {})
        attrs["__probe__"] = "1"
        payload["attrs"] = attrs
        dig = base_payload_digest(payload)
        base = replace(
            p.old_base_product,
            payload=payload,
            payload_digest=dig,
        )
        seed = replace(
            p.old_seed_product,
            linked_base_payload_digest=dig,
        )
        return replace(
            p,
            old_base_product=base,
            old_seed_product=seed,
            accounting=replace(
                p.accounting,
                overall_disposition=CaptureOverallDisposition.MISMATCHED,
            ),
        )

    codes = _reader_rejects(mutate)
    assert "frozen_source_payload_mismatch" in codes


def test_reader_rejects_missing_artifact_digest_recipe() -> None:
    def mutate(
        p: IndependentPredecessorCapture,
        _r: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        receipt = dict(p.execution_receipt)
        receipt.pop("artifact_digest_recipe", None)
        return replace(p, execution_receipt=receipt)

    codes = _reader_rejects(mutate)
    assert "artifact_digest_recipe_missing" in codes


def test_reader_rejects_cleared_base_observations_on_control() -> None:
    control = read_banked_capture("2002/1248")
    assert len(control.old_base_product.base_observations) >= 3
    cleared = replace(
        control,
        old_base_product=replace(
            control.old_base_product,
            base_observations=(),
        ),
    )
    with _read_capture_from_wire(cleared) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "base_observations_mismatch" in str(exc.value)


def test_enumeration_failure_retains_named_phase_and_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("synthetic enumeration failure")

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed._timeline_base_seed_rows",
        _boom,
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.FAILED
    assert capture.old_base_product.kind == "captured"
    assert capture.old_base_product.payload is not None
    assert capture.old_seed_product.kind is SeedProductKind.UNAVAILABLE
    assert any(
        p.phase == "enumerate_static_seed_rows"
        and p.disposition is CapturePhaseDisposition.FAILED
        for p in capture.accounting.phase_results
    )
    assert_valid_capture(capture, bind_frozen_source=False)
    with _read_capture_from_wire(capture) as path:
        read_capture(path, validate=True)


def _honest_enumeration_partial(
    monkeypatch: pytest.MonkeyPatch,
    work_id: str = "2002/1248",
):
    """Produce the Astra enumeration-failure partial with a retained base."""

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(work_id)

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("synthetic enumeration failure")

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed._timeline_base_seed_rows",
        _boom,
    )
    return capture_native_xml_static_seed(
        work_id,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )


def test_reader_rejects_partial_base_attr_inject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    assert partial.old_base_product.payload is not None
    payload = dict(partial.old_base_product.payload)
    attrs = dict(payload.get("attrs") or {})
    attrs["unwitnessed_attribute"] = "injected"
    payload["attrs"] = attrs
    dig = base_payload_digest(payload)
    mutated = replace(
        partial,
        old_base_product=replace(
            partial.old_base_product,
            payload=payload,
            payload_digest=dig,
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "frozen_source_payload_mismatch" in str(exc.value)


def test_reader_rejects_partial_base_cleared_observations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    assert len(partial.old_base_product.base_observations) >= 3
    mutated = replace(
        partial,
        old_base_product=replace(
            partial.old_base_product,
            base_observations=(),
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "base_observations_mismatch" in str(exc.value)


def test_reader_rejects_partial_base_language_sv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    mutated = replace(
        partial,
        expression_language="sv",
        frozen_input_manifest=replace(
            partial.frozen_input_manifest,
            expression_language="sv",
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "expression_language_source_mismatch" in str(exc.value)


def test_reader_rejects_partial_base_zeroed_source_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    mutated = replace(
        partial,
        old_base_product=replace(
            partial.old_base_product,
            source_input_digest="0" * 64,
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "base_source_digest_unlink" in str(exc.value)


def test_reader_rejects_mismatched_overall_without_phase_account() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            accounting=replace(
                p.accounting,
                overall_disposition=CaptureOverallDisposition.MISMATCHED,
            ),
        )
    )
    assert "mismatched_without_phase_account" in codes


def test_reader_rejects_undeclared_phase_row() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            accounting=replace(
                p.accounting,
                phase_results=p.accounting.phase_results
                + (
                    CapturePhaseResult(
                        phase="synthetic_phase",
                        disposition=CapturePhaseDisposition.COMPLETE,
                        detail="probe",
                    ),
                ),
            ),
        )
    )
    assert "undeclared_phase" in codes


def test_reader_rejects_undeclared_unsupported_phase_under_complete() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            accounting=replace(
                p.accounting,
                phase_results=p.accounting.phase_results
                + (
                    CapturePhaseResult(
                        phase="synthetic_phase",
                        disposition=CapturePhaseDisposition.UNSUPPORTED,
                        detail="probe",
                    ),
                ),
            ),
        )
    )
    assert (
        "undeclared_phase" in codes or "complete_with_failed_phase" in codes
    )


def test_reader_rejects_failed_overall_without_failed_phase(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    phases = tuple(
        p
        for p in partial.accounting.phase_results
        if p.phase != "enumerate_static_seed_rows"
    )
    mutated = replace(
        partial,
        accounting=replace(partial.accounting, phase_results=phases),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "failed_without_phase_account" in str(exc.value)


def test_reader_rejects_erased_source_census_residuals() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            correspondence=replace(
                p.correspondence,
                unmatched_source_notes=(
                    "SOURCE_EID_CENSUS raw_count=0 unique=0 "
                    "ir_raw_count=0 ir_unique=0",
                ),
            ),
        )
    )
    assert "source_eid_census_residual_mismatch" in codes


def test_reader_rejects_erased_ingest_observations() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    assert len(primary.old_base_product.ingest_observations) > 0
    mutated = replace(
        primary,
        old_base_product=replace(
            primary.old_base_product,
            ingest_observations=(),
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "ingest_observations_mismatch" in str(exc.value)


def test_malformed_ingest_projection_yields_named_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)

    def _bad_ingest(_ctx: object) -> tuple[dict[str, object], ...]:
        raise TypeError(
            "xml_ingest_observations[1] has unsupported element type "
            "object; refuse silent filter"
        )

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.project_ingest_observations",
        _bad_ingest,
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.FAILED
    assert capture.old_base_product.kind == "captured"
    assert capture.old_base_product.payload is not None
    assert any(
        p.phase == "retain_base_ir_jsonable"
        and p.disposition is CapturePhaseDisposition.FAILED
        for p in capture.accounting.phase_results
    )


def test_duplicate_seed_rows_yield_named_failure_not_escape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    import lawvm.finland.independent_predecessor_capture.native_xml_static_seed as ns
    from lawvm.core.ir import IRStatute

    orig_rows = ns._timeline_base_seed_rows
    orig_nodes = ns._iter_timeline_base_seed_nodes

    def dup_rows(
        statute: IRStatute,
        *,
        label_norm: Callable[[str], str] | None = None,
    ) -> list[object]:
        rows = list(orig_rows(statute, label_norm=label_norm))
        return rows + [rows[0]]

    def dup_nodes(statute: IRStatute) -> list[object]:
        nodes = list(orig_nodes(statute))
        return nodes + [nodes[0]]

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed._timeline_base_seed_rows",
        dup_rows,
    )
    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed._iter_timeline_base_seed_nodes",
        dup_nodes,
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.FAILED
    assert capture.old_base_product.kind == "captured"
    assert capture.old_seed_product.kind is SeedProductKind.UNAVAILABLE
    assert any(
        p.phase == "enumerate_static_seed_rows"
        and p.disposition is CapturePhaseDisposition.FAILED
        and "seed_vector_digest_root_error" in p.detail
        for p in capture.accounting.phase_results
    )


def test_banked_captures_bind_adapter_source_digest() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    digest = primary.execution_receipt.get("capture_adapter_source_digest")
    assert isinstance(digest, str) and len(digest) == 64
    from lawvm.finland.independent_predecessor_capture.native_xml_static_seed import (
        adapter_source_digest,
    )

    assert digest == adapter_source_digest()
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            execution_receipt={
                **dict(p.execution_receipt),
                "capture_adapter_source_digest": "0" * 64,
            },
        )
    )
    assert "capture_adapter_source_digest_mismatch" in codes


def test_reader_rejects_unavailable_tag_with_retained_corrupted_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Astra HIGH: unavailable tag must not exempt a retained payload."""

    partial = _honest_enumeration_partial(monkeypatch)
    assert partial.old_base_product.kind == "captured"
    assert partial.old_base_product.payload is not None
    payload = dict(partial.old_base_product.payload)
    attrs = dict(payload.get("attrs") or {})
    attrs["unwitnessed_attribute"] = "injected"
    payload["attrs"] = attrs
    dig = base_payload_digest(payload)
    mutated = replace(
        partial,
        old_base_product=replace(
            partial.old_base_product,
            kind="unavailable",
            payload=payload,
            payload_digest=dig,
            unavailable_reason="tag_flip_probe",
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "unavailable_base_retains_payload" in str(exc.value)
    comparison = compare_capture_base_to_payload(mutated, payload)
    assert comparison.equal is False
    assert scoped_comparison_is_clear(comparison) is False


def test_reader_rejects_deleted_retain_phase_with_retained_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    phases = tuple(
        p
        for p in partial.accounting.phase_results
        if p.phase != "retain_base_ir_jsonable"
    )
    mutated = replace(
        partial,
        accounting=replace(partial.accounting, phase_results=phases),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "retained_base_missing_retention_phase" in str(exc.value)


def test_reader_rejects_deleted_retain_phase_and_erased_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    phases = tuple(
        p
        for p in partial.accounting.phase_results
        if p.phase != "retain_base_ir_jsonable"
    )
    mutated = replace(
        partial,
        accounting=replace(partial.accounting, phase_results=phases),
        old_base_product=replace(
            partial.old_base_product,
            base_observations=(),
            ingest_observations=(),
            ingest_coverage=None,
            normalization_facts=(),
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "retained_base_missing_retention_phase" in str(exc.value)


def test_reader_rejects_invented_evidence_after_deleting_retain_phase(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = _honest_enumeration_partial(monkeypatch)
    phases = tuple(
        p
        for p in partial.accounting.phase_results
        if p.phase != "retain_base_ir_jsonable"
    )
    mutated = replace(
        partial,
        accounting=replace(partial.accounting, phase_results=phases),
        old_base_product=replace(
            partial.old_base_product,
            base_observations=({"kind": "invented"},),
            ingest_observations=({"kind": "invented"},),
            normalization_facts=({"kind": "invented"},),
            ingest_coverage={"invented": True},
        ),
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    message = str(exc.value)
    assert "retained_base_missing_retention_phase" in message or (
        "base_observations_mismatch" in message
        or "ingest_observations_mismatch" in message
    )


def test_reader_rejects_mismatched_retain_with_erased_evidence() -> None:
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            accounting=replace(
                p.accounting,
                overall_disposition=CaptureOverallDisposition.MISMATCHED,
                phase_results=tuple(
                    replace(
                        phase,
                        disposition=CapturePhaseDisposition.MISMATCHED,
                    )
                    if phase.phase == "retain_base_ir_jsonable"
                    else phase
                    for phase in p.accounting.phase_results
                ),
            ),
            old_base_product=replace(
                p.old_base_product,
                base_observations=(),
                ingest_observations=(),
                normalization_facts=(),
                ingest_coverage=None,
            ),
        )
    )
    assert (
        "base_observations_mismatch" in codes
        or "ingest_observations_mismatch" in codes
    )


def test_reader_rejects_invented_ingest_on_malformed_projection_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)

    def _bad_ingest(_ctx: object) -> tuple[dict[str, object], ...]:
        raise TypeError(
            "xml_ingest_observations[1] has unsupported element type "
            "object; refuse silent filter"
        )

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.project_ingest_observations",
        _bad_ingest,
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.FAILED
    invented = replace(
        capture,
        old_base_product=replace(
            capture.old_base_product,
            ingest_observations=({"kind": "invented"},),
        ),
    )
    with _read_capture_from_wire(invented) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "ingest_observations_mismatch" in str(exc.value)


def test_upstream_account_change_cannot_disappear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Astra MEDIUM: mutated upstream account must alter the capture digest."""

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    from dataclasses import replace as dc_replace

    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.stage_result import Residual
    from lawvm.corpus_store import get_corpus_store

    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    mutated_result = dc_replace(
        original,
        producer=dc_replace(
            original.producer,
            producer_revision="synthetic.upstream.account.probe.v0",
        ),
        account=dc_replace(
            original.account,
            residuals=original.account.residuals
            + (
                Residual(
                    kind="typed_residual",
                    reason="synthetic upstream residual must remain visible",
                    blocking=True,
                ),
            ),
        ),
    )

    class _Store:
        _archive = getattr(real_store, "_archive", None)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return mutated_result

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.artifact_digest != banked.artifact_digest
    assert capture.upstream_source_read.kind == "retained"
    assert (
        capture.upstream_source_read.producer_revision
        == "synthetic.upstream.account.probe.v0"
    )
    assert any(
        residual.get("reason")
        == "synthetic upstream residual must remain visible"
        for residual in capture.upstream_source_read.residuals
    )
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert any(
        residual.get("reason")
        == "synthetic upstream residual must remain visible"
        for residual in loaded.upstream_source_read.residuals
    )


def test_reader_rejects_erased_upstream_account() -> None:
    from lawvm.finland.independent_predecessor_capture.carriers import (
        UpstreamSourceReadProjection,
    )

    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            upstream_source_read=UpstreamSourceReadProjection(
                kind="unavailable",
                producer_id=None,
                producer_revision=None,
                claim=None,
                terminal_disposition=None,
                evidence_witnesses=(),
                residuals=(),
                findings=(),
                coverage=None,
                authority_source_admission=None,
                produced_content_digest=None,
                unavailable_reason="erased",
            ),
        )
    )
    assert "upstream_source_read_missing" in codes


def test_banked_captures_retain_custody_and_source_uses() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    # precommit_digest binds the recoverable precommit *record*, not native XML.
    assert primary.frozen_input_manifest.precommit_digest != (
        primary.frozen_input_manifest.expected_content_digest
    )
    assert primary.frozen_input_manifest.precommit_digest == (
        "01a867558e79309aa7524d5cc4955b102ba3a7bff1f53d6c080661bc8d1ba914"
    )
    custody = primary.source_basis.retained_byte_custody
    assert custody is not None
    assert custody.retained_byte_digest == (
        primary.source_basis.observed_content_digest
    )
    assert custody.archive_entry_name
    assert Path(custody.archive_path).is_file()
    assert {b.use_kind for b in primary.source_basis.source_use_bindings} == {
        "metadata",
        "body_structure",
        "body_text",
    }
    assert all(
        b.locator == primary.source_basis.locator
        for b in primary.source_basis.source_use_bindings
    )
    assert primary.upstream_source_read.kind == "retained"
    assert primary.upstream_source_read.producer_id
    assert primary.upstream_source_read.evidence_witnesses
    assert primary.upstream_source_read.coverage is not None
    assert primary.upstream_source_read.claim is not None
    assert primary.upstream_source_read.claim.get("request_id") == PRIMARY_WORK_ID


def test_reader_rejects_nonexistent_custody_archive_member() -> None:
    """Nonexistent archive/member custody must not ACCEPT."""

    from lawvm.finland.independent_predecessor_capture.carriers import (
        RetainedByteCustody,
    )

    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            source_basis=replace(
                p.source_basis,
                retained_byte_custody=RetainedByteCustody(
                    archive_path="/nonexistent/capture-source.farchive",
                    member_locator=p.source_basis.locator or "",
                    member_content_digest=p.source_basis.observed_content_digest
                    or "",
                    archive_entry_name="nonexistent-member.xml",
                    retained_byte_digest=p.source_basis.observed_content_digest
                    or "",
                ),
            ),
        )
    )
    assert "custody_archive_unrecoverable" in codes


def test_reader_rejects_wrong_source_use_locators() -> None:
    """Source-use locators must bind the retained source record."""

    from lawvm.finland.independent_predecessor_capture.carriers import (
        SourceUseBinding,
    )

    wrong = "finlex://sd/1997/29/fin/main.xml"
    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            source_basis=replace(
                p.source_basis,
                source_use_bindings=tuple(
                    SourceUseBinding(
                        use_kind=b.use_kind,
                        content_digest=b.content_digest,
                        locator=wrong,
                        binding_note=b.binding_note,
                    )
                    for b in p.source_basis.source_use_bindings
                ),
            ),
        )
    )
    assert "source_use_locator_unlink" in codes or (
        "source_use_custody_locator_unlink" in codes
    )


def test_reader_rejects_nonexistent_precommit_reference() -> None:
    """Nonexistent precommit reference must not ACCEPT."""

    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            frozen_input_manifest=replace(
                p.frozen_input_manifest,
                precommit_record_reference=(
                    'tests/data/nonexistent-review.md#native-byte-digests'
                ),
            ),
        )
    )
    assert "precommit_record_reference_unknown" in codes


def test_reader_rejects_erased_upstream_witnesses_and_coverage() -> None:
    """Erased upstream witnesses and null coverage must not ACCEPT."""

    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            upstream_source_read=replace(
                p.upstream_source_read,
                evidence_witnesses=(),
                coverage=None,
            ),
        )
    )
    assert "upstream_coverage_missing" in codes


def test_reader_rejects_wrong_upstream_request_id() -> None:
    """Upstream claim request_id must bind the capture subject."""

    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            upstream_source_read=replace(
                p.upstream_source_read,
                claim={
                    **dict(p.upstream_source_read.claim or {}),
                    "request_id": "1997/29",
                },
            ),
        )
    )
    assert "upstream_claim_request_unlink" in codes


def test_reader_rejects_invented_upstream_witness() -> None:
    """Invented evidence witness projection must not ACCEPT."""

    codes = _reader_rejects(
        lambda p, _r: replace(
            p,
            upstream_source_read=replace(
                p.upstream_source_read,
                evidence_witnesses=({"invented": True},),
            ),
        )
    )
    assert "upstream_evidence_witness_malformed" in codes


def test_reader_rejects_unavailable_erasure_of_returned_missing_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Returned unavailable terminal must not become kind=unavailable."""

    from dataclasses import replace as dc_replace

    from lawvm.core.source_read_result import (
        SourceReadDisposition,
        SourceReadProduced,
    )
    from lawvm.core.stage_result import Residual
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.independent_predecessor_capture.native_xml_static_seed import (
        unavailable_upstream_source_read,
    )

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    missing = original.unavailable(
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="synthetic returned unavailable terminal",
    )
    missing = dc_replace(
        missing,
        account=dc_replace(
            missing.account,
            residuals=(
                Residual(
                    kind="typed_residual",
                    reason="blocking residual on returned unavailable",
                    blocking=True,
                ),
            ),
        ),
    )

    class _Store:
        _archive = getattr(real_store, "_archive", None)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return missing

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.MISSING
    assert capture.upstream_source_read.kind == "retained"
    assert any(
        r.get("reason") == "blocking residual on returned unavailable"
        for r in capture.upstream_source_read.residuals
    )
    erased = replace(
        capture,
        upstream_source_read=unavailable_upstream_source_read("erased"),
    )
    with _read_capture_from_wire(erased) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "upstream_source_read_missing" in str(exc.value)



def test_reader_rejects_coherent_wrong_member_custody() -> None:
    """Replication member locator/entry must not satisfy primary digest custody."""

    from lawvm.finland.independent_predecessor_capture.carriers import (
        RetainedByteCustody,
        SourceUseBinding,
    )

    codes = _reader_rejects(
        lambda p, r: replace(
            p,
            source_basis=replace(
                p.source_basis,
                locator=r.source_basis.locator,
                retained_byte_custody=RetainedByteCustody(
                    archive_path=r.source_basis.retained_byte_custody.archive_path
                    if r.source_basis.retained_byte_custody
                    else "",
                    member_locator=r.source_basis.locator or "",
                    member_content_digest=p.source_basis.observed_content_digest
                    or "",
                    archive_entry_name=(
                        r.source_basis.retained_byte_custody.archive_entry_name
                        if r.source_basis.retained_byte_custody
                        else None
                    ),
                    retained_byte_digest=p.source_basis.observed_content_digest
                    or "",
                ),
                source_use_bindings=tuple(
                    SourceUseBinding(
                        use_kind=b.use_kind,
                        content_digest=b.content_digest,
                        locator=r.source_basis.locator,
                        binding_note=b.binding_note,
                    )
                    for b in p.source_basis.source_use_bindings
                ),
            ),
            upstream_source_read=replace(
                p.upstream_source_read,
                claim={
                    **dict(p.upstream_source_read.claim or {}),
                    "locator": r.source_basis.locator,
                },
            ),
        )
    )
    assert "custody_member_content_digest_mismatch" in codes


def test_reader_rejects_wrong_subject_precommit_record() -> None:
    """Precommit record must bind the capture subject's digest premise."""

    from lawvm.finland.independent_predecessor_capture.constants import (
        DIGEST_PRECOMMIT_REF,
        PRECOMMIT_RECORD_DIGESTS,
    )

    primary_ref = DIGEST_PRECOMMIT_REF[PRIMARY_WORK_ID]
    primary_rel = primary_ref.split("#", 1)[0]
    primary_digest = PRECOMMIT_RECORD_DIGESTS[primary_rel]
    slice_b = read_banked_capture("1990/1295")
    mutated = replace(
        slice_b,
        frozen_input_manifest=replace(
            slice_b.frozen_input_manifest,
            precommit_record_reference=primary_ref,
            precommit_digest=primary_digest,
        ),
        execution_receipt={
            **dict(slice_b.execution_receipt),
            "precommit_record_reference": primary_ref,
            "precommit_digest": primary_digest,
        },
    )
    with _read_capture_from_wire(mutated) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "precommit_record_subject_unlink" in str(exc.value)


def test_custody_failure_conserves_returned_upstream_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Post-return custody failure must not authorize upstream account erasure."""

    from dataclasses import replace as dc_replace

    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.stage_result import Residual
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.independent_predecessor_capture.constants import (
        PHASE_BIND_RETAINED_BYTE_CUSTODY,
    )
    from lawvm.finland.independent_predecessor_capture.native_xml_static_seed import (
        unavailable_upstream_source_read,
    )

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    mutated_result = dc_replace(
        original,
        producer=dc_replace(
            original.producer,
            producer_revision="independent-review-changed-producer",
        ),
        account=dc_replace(
            original.account,
            residuals=original.account.residuals
            + (
                Residual(
                    kind="typed_residual",
                    reason="blocking residual after returned staged read",
                    blocking=True,
                ),
            ),
        ),
    )

    class _ArchiveProxy:
        def __init__(self, real: object) -> None:
            self._real = real
            self._db_path = getattr(real, "_db_path", None)

        def resolve(self, locator: str) -> object:
            raise RuntimeError("independent review custody resolution failure")

    class _Store:
        def __init__(self) -> None:
            self._archive = _ArchiveProxy(_store_archive(real_store))

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return mutated_result

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert capture.accounting.overall_disposition is CaptureOverallDisposition.FAILED
    phase_by_name = {p.phase: p for p in capture.accounting.phase_results}
    assert phase_by_name["read_source_staged"].disposition is (
        CapturePhaseDisposition.COMPLETE
    )
    assert phase_by_name[PHASE_BIND_RETAINED_BYTE_CUSTODY].disposition is (
        CapturePhaseDisposition.FAILED
    )
    assert capture.upstream_source_read.kind == "retained"
    assert (
        capture.upstream_source_read.producer_revision
        == "independent-review-changed-producer"
    )
    assert any(
        r.get("reason") == "blocking residual after returned staged read"
        for r in capture.upstream_source_read.residuals
    )
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert loaded.upstream_source_read.kind == "retained"
    erased = replace(
        capture,
        upstream_source_read=unavailable_upstream_source_read("erased"),
    )
    with _read_capture_from_wire(erased) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "upstream_source_read_missing" in str(exc.value)


def test_reader_rejects_coerced_upstream_account_fields() -> None:
    """Canonical account types must refuse coerced/unchecked field shapes."""

    cases = (
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    producer_id="",
                    producer_revision="",
                ),
            ),
            "upstream_producer_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    claim={
                        **dict(p.upstream_source_read.claim or {}),
                        "source_role": None,
                    },
                ),
            ),
            "upstream_claim_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    coverage={
                        **dict(p.upstream_source_read.coverage or {}),
                        "totality_claimed": "false",
                    },
                ),
            ),
            "upstream_coverage_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    coverage={
                        **dict(p.upstream_source_read.coverage or {}),
                        "total": True,
                    },
                ),
            ),
            "upstream_coverage_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    residuals=(
                        {"kind": None, "reason": None, "blocking": False},
                    ),
                ),
            ),
            "upstream_residual_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    findings=({"invented": True},),
                ),
            ),
            "upstream_finding_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    authority_source_admission={"invented": True},
                ),
            ),
            "upstream_authority_admission_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    claim={
                        **dict(p.upstream_source_read.claim or {}),
                        "invented": True,
                    },
                ),
            ),
            "upstream_claim_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    coverage={
                        **dict(p.upstream_source_read.coverage or {}),
                        "invented": True,
                    },
                ),
            ),
            "upstream_coverage_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    residuals=(
                        {
                            "kind": "typed_residual",
                            "reason": "unknown-key probe",
                            "scope": "",
                            "source_unit_id": "",
                            "char_start": None,
                            "char_end": None,
                            "text": "",
                            "blocking": True,
                            "invented": True,
                        },
                    ),
                ),
            ),
            "upstream_residual_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    findings=(
                        {
                            "kind": "ELAB.SOURCE_PATHOLOGY",
                            "role": "observation",
                            "stage": "source_read",
                            "detail": {"note": "unknown-key probe"},
                            "source_statute": "",
                            "blocking": False,
                            "invented": True,
                        },
                    ),
                ),
            ),
            "upstream_finding_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    authority_source_admission={
                        **dict(p.upstream_source_read.authority_source_admission or {}),
                        "invented": True,
                    },
                ),
            ),
            "upstream_authority_admission_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    findings=(
                        {
                            "kind": "ELAB.SOURCE_PATHOLOGY",
                            "role": "observation",
                            "stage": "source_read",
                            "detail": {},
                            "source_statute": "",
                            "blocking": "false",
                        },
                    ),
                ),
            ),
            "upstream_finding_malformed",
        ),
        (
            lambda p: replace(
                p,
                upstream_source_read=replace(
                    p.upstream_source_read,
                    authority_source_admission={
                        **dict(p.upstream_source_read.authority_source_admission or {}),
                        "admitted": "true",
                    },
                ),
            ),
            "upstream_authority_admission_malformed",
        ),
    )
    for mutate, expected in cases:
        codes = _reader_rejects(lambda p, _r, m=mutate: m(p))
        assert expected in codes, (expected, codes)


def test_reader_rejects_terminal_digest_unlink_without_byte_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Upstream terminal/digest must match the obtained-read receipt without custody."""

    from lawvm.core.source_read_result import (
        SourceReadDisposition,
        SourceReadProduced,
    )
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.independent_predecessor_capture.constants import (
        PHASE_BIND_RETAINED_BYTE_CUSTODY,
    )

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    observed = banked.source_basis.observed_content_digest
    assert observed is not None

    class _ArchiveProxy:
        def __init__(self, real: object) -> None:
            self._real = real
            self._db_path = getattr(real, "_db_path", None)

        def resolve(self, locator: str) -> object:
            raise RuntimeError("terminal-digest probe custody failure")

    class _CustodyFailStore:
        def __init__(self) -> None:
            self._archive = _ArchiveProxy(_store_archive(real_store))

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return original

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _CustodyFailStore(),
    )
    custody_fail = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert custody_fail.accounting.overall_disposition is (
        CaptureOverallDisposition.FAILED
    )
    assert custody_fail.source_basis.bytes_retained is False
    assert custody_fail.source_basis.read_disposition == "produced"
    assert custody_fail.source_basis.observed_content_digest == observed
    phase_by_name = {p.phase: p for p in custody_fail.accounting.phase_results}
    assert phase_by_name[PHASE_BIND_RETAINED_BYTE_CUSTODY].disposition is (
        CapturePhaseDisposition.FAILED
    )
    with _read_capture_from_wire(custody_fail) as path:
        loaded = read_capture(path, validate=True)
    assert loaded.upstream_source_read.produced_content_digest == observed

    zeros = "0" * 64
    wrong_digest = replace(
        custody_fail,
        upstream_source_read=replace(
            custody_fail.upstream_source_read,
            produced_content_digest=zeros,
        ),
    )
    with _read_capture_from_wire(wrong_digest) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "upstream_produced_digest_unlink" in str(exc.value)

    wrong_terminal = replace(
        custody_fail,
        upstream_source_read=replace(
            custody_fail.upstream_source_read,
            terminal_disposition="source_not_present",
            produced_content_digest=None,
        ),
    )
    with _read_capture_from_wire(wrong_terminal) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "upstream_disposition_basis_unlink" in str(exc.value)

    missing = original.unavailable(
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="terminal-digest probe returned unavailable",
    )

    class _MissingStore:
        _archive = _store_archive(real_store)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return missing

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _MissingStore(),
    )
    missing_cap = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert missing_cap.upstream_source_read.kind == "retained"
    assert missing_cap.upstream_source_read.terminal_disposition == (
        "source_not_present"
    )
    with _read_capture_from_wire(missing_cap) as path:
        read_capture(path, validate=True)
    forged_produced = replace(
        missing_cap,
        upstream_source_read=replace(
            missing_cap.upstream_source_read,
            terminal_disposition="produced",
            produced_content_digest=observed,
        ),
    )
    with _read_capture_from_wire(forged_produced) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "upstream_disposition_basis_unlink" in str(exc.value)

    class _RaisedStore:
        _archive = _store_archive(real_store)

        def read_source_staged(self, sid: str) -> object:
            raise RuntimeError("terminal-digest probe raised read")

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _RaisedStore(),
    )
    raised = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert raised.upstream_source_read.kind == "unavailable"
    assert raised.source_basis.read_disposition == "read_source_staged_raised"
    with _read_capture_from_wire(raised) as path:
        read_capture(path, validate=True)
    forged_unavailable = replace(
        raised,
        upstream_source_read=replace(
            raised.upstream_source_read,
            terminal_disposition="produced",
            produced_content_digest=observed,
        ),
    )
    with _read_capture_from_wire(forged_unavailable) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "unavailable_upstream_retains_account" in str(exc.value)

    # Whole-account substitution onto an explicit pre-result failure must refuse
    # for both produced and returned-unavailable retained terminals.
    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: real_store,
    )
    healthy = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert healthy.upstream_source_read.kind == "retained"
    assert healthy.upstream_source_read.terminal_disposition == "produced"
    forged_produced_account = replace(
        raised,
        upstream_source_read=healthy.upstream_source_read,
    )
    with _read_capture_from_wire(forged_produced_account) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "retained_upstream_without_returned_result" in str(exc.value)

    forged_missing_account = replace(
        raised,
        upstream_source_read=missing_cap.upstream_source_read,
    )
    with _read_capture_from_wire(forged_missing_account) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "retained_upstream_without_returned_result" in str(exc.value)


def test_reader_rejects_contradictory_witness_digest_fields() -> None:
    """Flat and nested witness digests must agree on the retained projection."""

    zeros = "0" * 64

    def mutate(
        primary: IndependentPredecessorCapture,
        _replica: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        witness = dict(primary.upstream_source_read.evidence_witnesses[0])
        nested = dict(cast(dict[str, object], witness["digest_witness"]))
        nested["digest"] = zeros
        witness["digest_witness"] = nested
        return replace(
            primary,
            upstream_source_read=replace(
                primary.upstream_source_read,
                evidence_witnesses=(witness,),
            ),
        )

    codes = _reader_rejects(mutate)
    assert "upstream_evidence_witness_malformed" in codes


def test_production_finding_and_admission_survive_accepting_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Typed finding + source admission through the store seam must ACCEPT."""

    from dataclasses import replace as dc_replace

    from lawvm.core.phase_result import Finding
    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.stage_result import Residual
    from lawvm.corpus_store import get_corpus_store

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    assert original.account.authority.source_admission is not None
    mutated = dc_replace(
        original,
        account=dc_replace(
            original.account,
            findings=original.account.findings
            + (
                Finding(
                    kind="ELAB.SOURCE_PATHOLOGY",
                    role="observation",
                    stage="source_read",
                    detail={"note": "typed finding control beside admission"},
                    blocking=False,
                ),
            ),
            residuals=original.account.residuals
            + (
                Residual(
                    kind="typed_residual",
                    reason="typed residual beside finding",
                    blocking=False,
                ),
            ),
        ),
    )

    class _Store:
        _archive = _store_archive(real_store)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return mutated

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert any(
        f.get("kind") == "ELAB.SOURCE_PATHOLOGY"
        and f.get("detail", {}).get("note")
        == "typed finding control beside admission"
        for f in capture.upstream_source_read.findings
    )
    assert capture.upstream_source_read.authority_source_admission is not None
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert any(
        f.get("kind") == "ELAB.SOURCE_PATHOLOGY"
        for f in loaded.upstream_source_read.findings
    )
    assert loaded.upstream_source_read.authority_source_admission is not None


def test_production_source_witness_metadata_survives_accepting_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Honest SourceWitness metadata through the store seam must ACCEPT."""

    from dataclasses import replace as dc_replace

    from lawvm.core.source_read_result import SourceReadProduced, SourceReadProducer
    from lawvm.core.source_witness import SourceWitness
    from lawvm.core.stage_result import EvidenceBundle, Residual
    from lawvm.corpus_store import get_corpus_store

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    meta_witness = SourceWitness(
        source_role="source_note",
        metadata={"publisher_note": "retained source observation"},
    )
    mutated = dc_replace(
        original,
        producer=SourceReadProducer(
            producer_id=original.producer.producer_id,
            producer_revision=f"{original.producer.producer_revision}+meta",
        ),
        account=dc_replace(
            original.account,
            evidence=EvidenceBundle(
                witnesses=original.account.evidence.witnesses + (meta_witness,),
            ),
            residuals=original.account.residuals
            + (
                Residual(
                    kind="typed_residual",
                    reason="blocking residual beside typed witness metadata",
                    blocking=True,
                ),
            ),
        ),
    )

    class _Store:
        _archive = _store_archive(real_store)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return mutated

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert any(
        w.get("source_role") == "source_note"
        and w.get("publisher_note") == "retained source observation"
        for w in capture.upstream_source_read.evidence_witnesses
    )
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert any(
        w.get("source_role") == "source_note"
        and w.get("publisher_note") == "retained source observation"
        for w in loaded.upstream_source_read.evidence_witnesses
    )


def _capture_with_appended_source_witness(
    monkeypatch: pytest.MonkeyPatch,
    witness: object,
) -> IndependentPredecessorCapture:
    """Production-capture a primary bank with one extra EvidenceBundle witness."""

    from dataclasses import replace as dc_replace

    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.core.source_witness import SourceWitness
    from lawvm.core.stage_result import EvidenceBundle
    from lawvm.corpus_store import get_corpus_store

    assert isinstance(witness, SourceWitness)
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    real_store = get_corpus_store(readonly=True)
    original = real_store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(original.value, SourceReadProduced)
    mutated = dc_replace(
        original,
        account=dc_replace(
            original.account,
            evidence=EvidenceBundle(
                witnesses=original.account.evidence.witnesses + (witness,),
            ),
        ),
    )

    class _Store:
        _archive = _store_archive(real_store)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return mutated

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    return capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )


def test_production_optional_preview_without_digest_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bounded preview with absent optional preview_digest must ACCEPT."""

    from lawvm.core.source_witness import SourceWitness

    witness = SourceWitness(
        source_role="source_note",
        bounded_preview="retained source preview",
    )
    assert "preview_digest" not in witness.to_dict()
    capture = _capture_with_appended_source_witness(monkeypatch, witness)
    retained = [
        w
        for w in capture.upstream_source_read.evidence_witnesses
        if w.get("source_role") == "source_note"
        and w.get("bounded_preview") == "retained source preview"
    ]
    assert retained == [
        {"source_role": "source_note", "bounded_preview": "retained source preview"}
    ]
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert any(
        w.get("source_role") == "source_note"
        and w.get("bounded_preview") == "retained source preview"
        and "preview_digest" not in w
        for w in loaded.upstream_source_read.evidence_witnesses
    )


def test_production_optional_preview_without_digest_with_metadata_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Optional-digest preview plus typed metadata must ACCEPT together."""

    from lawvm.core.source_witness import SourceWitness

    witness = SourceWitness(
        source_role="source_note",
        bounded_preview="retained source preview",
        metadata={"publisher_note": "retained source observation"},
    )
    capture = _capture_with_appended_source_witness(monkeypatch, witness)
    assert any(
        w.get("source_role") == "source_note"
        and w.get("bounded_preview") == "retained source preview"
        and w.get("publisher_note") == "retained source observation"
        and "preview_digest" not in w
        for w in capture.upstream_source_read.evidence_witnesses
    )
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert any(
        w.get("source_role") == "source_note"
        and w.get("bounded_preview") == "retained source preview"
        and w.get("publisher_note") == "retained source observation"
        and "preview_digest" not in w
        for w in loaded.upstream_source_read.evidence_witnesses
    )


def test_production_explicit_matching_preview_digest_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit matching typed preview digest remains an accepting control."""

    import hashlib

    from lawvm.core.source_witness import DigestWitness, SourceWitness

    preview = "retained source preview"
    digest_hex = hashlib.sha256(preview.encode("utf-8")).hexdigest()
    witness = SourceWitness(
        source_role="source_note",
        bounded_preview=preview,
        preview_digest=DigestWitness(digest_algorithm="sha256", digest=digest_hex),
        metadata={"publisher_note": "retained source observation"},
    )
    capture = _capture_with_appended_source_witness(monkeypatch, witness)
    with _read_capture_from_wire(capture) as path:
        loaded = read_capture(path, validate=True)
    assert any(
        w.get("source_role") == "source_note"
        and w.get("bounded_preview") == preview
        and w.get("preview_digest") == digest_hex
        and w.get("publisher_note") == "retained source observation"
        for w in loaded.upstream_source_read.evidence_witnesses
    )


def test_reader_rejects_contradictory_preview_digest_alias() -> None:
    """text_preview_sha256 must agree with retained preview_digest."""

    zeros = "0" * 64

    def mutate(
        primary: IndependentPredecessorCapture,
        _replica: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        import hashlib

        from lawvm.core.source_witness import DigestWitness, SourceWitness

        preview = "alias contradiction preview"
        digest_hex = hashlib.sha256(preview.encode("utf-8")).hexdigest()
        honest = SourceWitness(
            source_role="source_note",
            bounded_preview=preview,
            preview_digest=DigestWitness(
                digest_algorithm="sha256", digest=digest_hex
            ),
        ).to_dict()
        contradictory = dict(honest)
        contradictory["text_preview_sha256"] = zeros
        return replace(
            primary,
            upstream_source_read=replace(
                primary.upstream_source_read,
                evidence_witnesses=(
                    *primary.upstream_source_read.evidence_witnesses,
                    contradictory,
                ),
            ),
        )

    codes = _reader_rejects(mutate)
    assert "upstream_evidence_witness_malformed" in codes


def test_reader_rejects_contradictory_text_preview_alias() -> None:
    """text_preview must agree with retained bounded_preview."""

    def mutate(
        primary: IndependentPredecessorCapture,
        _replica: IndependentPredecessorCapture,
    ) -> IndependentPredecessorCapture:
        from lawvm.core.source_witness import SourceWitness

        honest = SourceWitness(
            source_role="source_note",
            bounded_preview="retained source preview",
        ).to_dict()
        contradictory = dict(honest)
        contradictory["text_preview"] = "different preview text"
        return replace(
            primary,
            upstream_source_read=replace(
                primary.upstream_source_read,
                evidence_witnesses=(
                    *primary.upstream_source_read.evidence_witnesses,
                    contradictory,
                ),
            ),
        )

    codes = _reader_rejects(mutate)
    assert "upstream_evidence_witness_malformed" in codes


def test_inline_duplicate_source_eid_refuses_exact_anchor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Source-population duplicate lost in IR must not yield EXACT_ANCHOR."""

    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"
    banked = read_banked_capture(PRIMARY_WORK_ID)
    from lawvm.corpus_store import get_corpus_store
    from lawvm.core.source_read_result import SourceReadProduced

    from dataclasses import replace as dc_replace

    store = get_corpus_store(readonly=True)
    staged = store.read_source_staged(PRIMARY_WORK_ID)
    assert isinstance(staged.value, SourceReadProduced)
    text = staged.value.data.decode("utf-8")
    # Astra witness: inline <b eId="sec_1"> inside the first body paragraph so
    # the source population has two sec_1 occurrences while IR retains one.
    marker = "<p"
    at = text.find(marker)
    if at < 0:
        pytest.skip("primary XML lacks paragraph open for inline eId probe")
    gt = text.find(">", at)
    if gt < 0:
        pytest.skip("malformed paragraph open in primary XML")
    synthetic = (
        text[: gt + 1] + '<b eId="sec_1">witness</b>' + text[gt + 1 :]
    ).encode("utf-8")
    synthetic_result = dc_replace(
        staged,
        value=SourceReadProduced(data=synthetic),
    )

    from lawvm.finland.independent_predecessor_capture.project import sha256_hex

    digest = sha256_hex(synthetic)

    class _Store:
        _archive = _archive_with_member_bytes(_store_archive(store), synthetic)

        def read_source_staged(self, sid: str) -> object:
            assert sid == PRIMARY_WORK_ID
            return synthetic_result

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.validate.get_corpus_store",
        lambda *, readonly=True: _Store(),
    )
    # Reader re-opens the archive path via Farchive; keep member digest honest.
    monkeypatch.setattr(
        "farchive.Farchive",
        lambda path, readonly=True: _archive_with_member_bytes(_store_archive(store), synthetic),
    )
    monkeypatch.setitem(
        __import__(
            "lawvm.finland.independent_predecessor_capture.constants",
            fromlist=["PRECOMMITTED_NATIVE_DIGESTS"],
        ).PRECOMMITTED_NATIVE_DIGESTS,
        PRIMARY_WORK_ID,
        digest,
    )
    capture = capture_native_xml_static_seed(
        PRIMARY_WORK_ID,
        code_commit=banked.code_commit,
        dependency_lockfile_identity=banked.dependency_lockfile_identity,
    )
    assert any(
        "DUPLICATE_SOURCE_EID" in note and "sec_1" in note
        for note in capture.correspondence.unmatched_source_notes
    )
    exact_sec_1 = [
        a
        for a in capture.correspondence.anchors
        if a.source_eid == "sec_1"
        and a.anchor_status is CorrespondenceStatus.EXACT_ANCHOR
    ]
    assert exact_sec_1 == []
    with _read_capture_from_wire(capture) as path:
        # Accepting reader must not advertise EXACT for the surviving IR node.
        loaded = read_capture(path, validate=True)
    assert all(
        a.anchor_status is not CorrespondenceStatus.EXACT_ANCHOR
        for a in loaded.correspondence.anchors
        if a.source_eid == "sec_1"
    )


def test_malformed_base_payload_reports_base_payload_unreadable() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    malformed_base = replace(
        primary.old_base_product,
        payload={"kind": "not-a-kind"},
    )
    candidate = replace(primary, old_base_product=malformed_base)
    with _read_capture_from_wire(candidate) as path:
        with pytest.raises(AssertionError) as exc:
            read_capture(path, validate=True)
    assert "base_payload_unreadable" in str(exc.value)


def test_unexpected_irnode_decode_fault_propagates_through_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise(_payload: object) -> object:
        raise RuntimeError("injected decode fault")

    primary = read_banked_capture(PRIMARY_WORK_ID)
    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.validate.irnode_from_dict",
        _raise,
    )
    with _read_capture_from_wire(primary) as path:
        with pytest.raises(RuntimeError, match="injected decode fault"):
            read_capture(path, validate=True)


def test_unexpected_timeline_rederive_fault_propagates_through_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise(_statute: object, *, label_norm: object = None) -> object:
        raise RuntimeError("injected timeline fault")

    primary = read_banked_capture(PRIMARY_WORK_ID)
    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.validate._timeline_base_seed_rows",
        _raise,
    )
    with _read_capture_from_wire(primary) as path:
        with pytest.raises(RuntimeError, match="injected timeline fault"):
            read_capture(path, validate=True)


def test_unexpected_timeline_nodes_rederive_fault_propagates_through_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)

    def _rows(_statute: object, *, label_norm: object = None) -> object:
        return primary.old_seed_product.rows

    def _raise_nodes(_statute: object) -> object:
        raise RuntimeError("injected nodes fault")

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.validate._timeline_base_seed_rows",
        _rows,
    )
    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.validate._iter_timeline_base_seed_nodes",
        _raise_nodes,
    )
    with _read_capture_from_wire(primary) as path:
        with pytest.raises(RuntimeError, match="injected nodes fault"):
            read_capture(path, validate=True)
