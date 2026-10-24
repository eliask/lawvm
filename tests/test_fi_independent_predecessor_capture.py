"""Independent predecessor capture reader + READY linkage falsifiers.

BANK evidence only. Does not mint CheckedFinlandBaseOrigin, clear 4a, or claim
full ``prepare_replay_plan`` production capture.
"""

import copy
import os
from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRNodeKind
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.finland.independent_predecessor_capture import (
    CAPTURE_PROFILE_ID,
    CAPTURE_WORK_IDS,
    CONTROL_WORK_IDS,
    PRIMARY_WORK_ID,
    REPLICATION_WORK_ID,
    SCHEMA_ID,
    AssessedSourceHorizon,
    CaptureOverallDisposition,
    HorizonEvidenceKind,
    SeedDateState,
    SeedProductKind,
    assert_valid_capture,
    banked_path,
    capture_from_jsonable,
    capture_native_xml_static_seed,
    capture_to_jsonable,
    compute_artifact_digest,
    read_banked_capture,
    reseal_after_product_tamper_still_fails,
    swap_work_products_breaks_linkage,
    validate_independent_predecessor_capture,
)
from lawvm.finland.independent_predecessor_capture.project import (
    base_payload_digest,
)
from lawvm.finland.independent_predecessor_capture.validate import (
    full_payload_differs_when_text_hash_stable,
)


def _require_cache_only() -> None:
    assert os.environ.get("LAWVM_TRANSPARENT_CACHE_ONLY", "1") == "1"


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


def test_banked_controls_retained_under_same_profile() -> None:
    for work_id in CONTROL_WORK_IDS:
        path = banked_path(work_id)
        assert path.is_file(), work_id
        capture = read_banked_capture(work_id)
        assert capture.capture_profile == CAPTURE_PROFILE_ID
        assert capture.work_id == work_id
        # Controls may complete as IR/seed captures; horizon stays unresolved.
        assert (
            capture.horizon_assessment.assessed_label
            is AssessedSourceHorizon.UNRESOLVED
        )
        if work_id == "1990/1295":
            notes = capture.correspondence.old_only_or_outside_scope_notes
            assert any("bss_full_work_withheld" in note for note in notes)
            assert any("1997_29" in note for note in notes)


def test_swap_raw_products_between_natives_breaks_linkage() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    replica = read_banked_capture(REPLICATION_WORK_ID)
    violations = swap_work_products_breaks_linkage(primary, replica)
    codes = {v.code for v in violations}
    assert "seed_base_unlink" in codes or "base_source_digest_unlink" in codes or (
        "seed_statute_unlink" in codes
    )
    # Outer reseal alone cannot make the swapped products valid for primary.
    assert any(
        code
        in {
            "seed_base_unlink",
            "base_source_digest_unlink",
            "seed_statute_unlink",
            "complete_digest_mismatch",
            "anchor_content_unlink",
            "correspondence_count_mismatch",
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
    # Banked payload digest also changes when attrs change.
    assert base_payload_digest(left) != base_payload_digest(right)


def test_seed_row_removal_breaks_conservation() -> None:
    primary = read_banked_capture(PRIMARY_WORK_ID)
    assert primary.old_seed_product.rows
    shortened = replace(
        primary.old_seed_product,
        rows=primary.old_seed_product.rows[:-1],
        row_identity_roots=primary.old_seed_product.row_identity_roots[:-1],
        # Keep declared count and vector digest stale to force conservation fails.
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
    # SeqRoot rejects duplicate leaf hashes; digest recompute or identity fails.
    assert any(
        v.code
        in {
            "seed_vector_digest_mismatch",
            "correspondence_count_mismatch",
            "seed_row_identity_mismatch",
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
    assert "horizon_overclaim" in codes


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


def test_missing_work_retains_named_phase_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_cache_only()
    os.environ["LAWVM_TRANSPARENT_CACHE_ONLY"] = "1"

    class _FakeUnavailable:
        disposition = "source_not_present"
        reason = "synthetic missing source for capture falsifier"

    class _FakeAccount:
        terminal_disposition = "source_not_present"

    class _FakeClaim:
        provider_profile_id = "test.fake"
        source_role = "amendment_source_xml"
        locator = None
        source_lane = None

    class _FakeResult:
        value = _FakeUnavailable()
        account = _FakeAccount()
        claim = _FakeClaim()

    class _FakeStore:
        def read_source_staged(self, sid: str) -> _FakeResult:
            assert sid == "2099/1"
            return _FakeResult()

    monkeypatch.setattr(
        "lawvm.finland.independent_predecessor_capture.native_xml_static_seed.get_corpus_store",
        lambda *, readonly=True: _FakeStore(),
    )
    # Provide a temporary expected digest so the entrypoint can start.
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
        "synthetic_test_precommit",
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
    assert_valid_capture(capture)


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
