"""Tests for the banked independent L3 certified-transition fold model.

These tests drive the test-only checker model, not a production checker or
writer-side helper. They also pin the important negative cases: an invalid
precondition, a missing payload blob, same-date target duplication,
checkpoint drift, and the anchor-or-residual rule.
"""

import hashlib
from dataclasses import replace
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, seq_root, set_root
from tests.fixtures.certificate_checker_model.trace_checker import (
    TRACE_CONTENT_DOMAIN,
    TRACE_CONTENT_ROOT_DOMAIN,
    TRACE_COVERAGE_DOMAIN,
    TRACE_MATERIALIZATION_DOMAIN,
    TRACE_POTENTIAL_OPERATION_COVERAGE_DOMAIN,
    TRACE_SOURCE_UNIT_COVERAGE_DOMAIN,
    TRACE_STATE_ROOT_DOMAIN,
    TRACE_TRACE_ROOT_DOMAIN,
    TRACE_TRANSITION_DOMAIN,
    TraceCheckInput,
    TraceCheckStatus,
    TraceViolationCode,
    check_certified_trace,
)

def _structural_hash(node: dict[str, JsonValue]) -> str:
    digest = hashlib.sha256()

    def visit(current: dict[str, JsonValue]) -> None:
        for key, separator in (("kind", b"\x00"), ("label", b"\x00"), ("text", b"\x01")):
            digest.update(cast(str, current[key]).encode("utf-8"))
            digest.update(separator)
        for child in cast(list[dict[str, JsonValue]], current["children"]):
            visit(child)
        digest.update(b"\x02")

    visit(node)
    return digest.hexdigest()


def _blob(text: str) -> tuple[dict[str, JsonValue], str]:
    content: dict[str, JsonValue] = {
        "kind": "section",
        "label": "1",
        "text": text,
        "children": [],
    }
    content_hash = "sha256:" + _structural_hash(content)
    return {"content_hash": content_hash, "content_json": content}, content_hash


def _covering_state_hash(state: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for address in sorted(state):
        digest.update(address.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(state[address].removeprefix("sha256:").encode("utf-8"))
        digest.update(b"\x01")
    return "sha256:" + digest.hexdigest()


def _input(*, source_refs: list[str] | None = None) -> TraceCheckInput:
    blob, content_hash = _blob("A")
    refs = source_refs or []
    transition: dict[str, JsonValue] = {
        "schema": "lawvm.certified_tree_transition.v1",
        "transition_id": "t000001:2020-01-01:section:1",
        "sequence": 1,
        "effective_date": "2020-01-01",
        "action": "set_subtree",
        "target_address": "section:1",
        "pre_hash": "",
        "post_hash": content_hash,
        "payload_hash": content_hash,
        "source_refs": refs,
        "source_anchors": [],
    }
    checkpoint: dict[str, JsonValue] = {
        "schema": "lawvm.state_root.v0",
        "date": "2020-01-01",
        "tree_hash": _covering_state_hash({"section:1": content_hash}),
        "active_unit_count": 1,
    }
    transition_core = {
        key: transition[key]
        for key in (
            "transition_id",
            "sequence",
            "effective_date",
            "action",
            "target_address",
            "pre_hash",
            "post_hash",
            "payload_hash",
            "source_refs",
            "source_anchors",
        )
    }
    transition_root = seq_root(
        TRACE_TRACE_ROOT_DOMAIN,
        [leaf_hash(TRACE_TRANSITION_DOMAIN, transition_core)],
    )
    content_root = set_root(
        TRACE_CONTENT_ROOT_DOMAIN,
        [leaf_hash(TRACE_CONTENT_DOMAIN, blob)],
    )
    materialization_root = seq_root(
        TRACE_MATERIALIZATION_DOMAIN,
        [leaf_hash(TRACE_STATE_ROOT_DOMAIN, checkpoint)],
    )
    return TraceCheckInput(
        transition_rows=(transition,),
        checkpoint_rows=(checkpoint,),
        content_blob_rows=(blob,),
        expected_transition_root=transition_root,
        expected_content_blobs_root=content_root,
        expected_materialization_root=materialization_root,
    )


def test_valid_trace_folds_and_recomputes_all_roots() -> None:
    result = check_certified_trace(_input())
    content_hash = cast(str, _input().content_blob_rows[0]["content_hash"])

    assert result.status is TraceCheckStatus.VALID
    assert result.violations == ()
    assert result.transition_root is not None
    assert result.content_blobs_root is not None
    assert result.materialization_root is not None
    assert result.final_state_root == _covering_state_hash(
        {"section:1": content_hash}
    )


def test_pre_hash_mismatch_is_rejected_by_fixture_fold() -> None:
    valid = _input()
    row = dict(valid.transition_rows[0])
    row["pre_hash"] = "sha256:" + "a" * 64
    result = check_certified_trace(replace(valid, transition_rows=(row,)))

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.PRE_HASH_MISMATCH)


def test_malformed_hash_is_a_typed_row_violation() -> None:
    valid = _input()
    row = dict(valid.transition_rows[0])
    row["post_hash"] = "not-a-hash"
    result = check_certified_trace(replace(valid, transition_rows=(row,)))

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.MALFORMED_ROW)


def test_present_row_schema_must_match_context() -> None:
    valid = _input()
    row = dict(valid.transition_rows[0])
    row["schema"] = "lawvm.certified_tree_transition.v0"
    result = check_certified_trace(replace(valid, transition_rows=(row,)))

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.UNKNOWN_SCHEMA)


def test_missing_payload_blob_is_uncheckable_not_clean() -> None:
    valid = _input()
    result = check_certified_trace(replace(valid, content_blob_rows=()))

    assert result.status is TraceCheckStatus.UNCHECKABLE_MISSING_ARTIFACTS
    assert result.has_code(TraceViolationCode.MISSING_ARTIFACT)


def test_same_date_duplicate_target_is_visible() -> None:
    valid = _input()
    second = dict(valid.transition_rows[0])
    second["sequence"] = 2
    second["transition_id"] = "t000002:2020-01-01:section:1"
    result = check_certified_trace(replace(valid, transition_rows=(valid.transition_rows[0], second)))

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.DUPLICATE_TARGET_IN_BATCH)


def test_checkpoint_drift_is_rejected() -> None:
    valid = _input()
    checkpoint = dict(valid.checkpoint_rows[0])
    checkpoint["active_unit_count"] = 2
    result = check_certified_trace(replace(valid, checkpoint_rows=(checkpoint,)))

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.CHECKPOINT_MISMATCH)


def test_source_ref_requires_anchor_or_explicit_residual() -> None:
    result = check_certified_trace(_input(source_refs=["source-a"]))
    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.SOURCE_ANCHOR_MISSING)


def test_byte_anchor_is_verified_independently() -> None:
    valid = _input(source_refs=["source-a"])
    row = dict(valid.transition_rows[0])
    source = b"amend section 1"
    row["source_anchors"] = [
        {
            "source_artifact_id": "source-a",
            "span_unit": "byte",
            "span": [0, len(source)],
            "quote_hash": "sha256:" + hashlib.sha256(source).hexdigest(),
        }
    ]
    core = {
        key: row[key]
        for key in (
            "transition_id",
            "sequence",
            "effective_date",
            "action",
            "target_address",
            "pre_hash",
            "post_hash",
            "payload_hash",
            "source_refs",
            "source_anchors",
        )
    }
    result = check_certified_trace(
        replace(
            valid,
            transition_rows=(row,),
            source_bytes={"source-a": source},
            expected_transition_root=seq_root(
                TRACE_TRACE_ROOT_DOMAIN,
                [leaf_hash(TRACE_TRANSITION_DOMAIN, core)],
            ),
        )
    )
    assert result.status is TraceCheckStatus.VALID
    assert result.source_anchor_check_performed is True


def test_missing_anchor_source_bytes_are_uncheckable() -> None:
    valid = _input(source_refs=["source-a"])
    row = dict(valid.transition_rows[0])
    row["source_anchors"] = [
        {
            "source_artifact_id": "source-a",
            "span_unit": "byte",
            "span": [0, 1],
            "quote_hash": "sha256:" + "a" * 64,
        }
    ]
    result = check_certified_trace(replace(valid, transition_rows=(row,)))
    assert result.status is TraceCheckStatus.UNCHECKABLE_MISSING_ARTIFACTS
    assert result.has_code(TraceViolationCode.MISSING_ARTIFACT)


def _coverage_anchor(source_id: str) -> dict[str, JsonValue]:
    return {
        "source_artifact_id": source_id,
        "span_unit": "byte",
        "span": [0, 0],
        "quote_hash": "sha256:" + "0" * 64,
    }


def _with_valid_coverage(valid: TraceCheckInput | None = None) -> TraceCheckInput:
    base = valid or _input()
    transition = dict(base.transition_rows[0])
    transition["source_refs"] = ["source-a"]
    core = {
        key: transition[key]
        for key in (
            "transition_id",
            "sequence",
            "effective_date",
            "action",
            "target_address",
            "pre_hash",
            "post_hash",
            "payload_hash",
            "source_refs",
            "source_anchors",
        )
    }
    transition_root = seq_root(
        TRACE_TRACE_ROOT_DOMAIN,
        [leaf_hash(TRACE_TRANSITION_DOMAIN, core)],
    )
    source_row: dict[str, JsonValue] = {
        "source_unit_id": "source-a:document",
        "source_unit_status": "compiled",
        "classification": "operative",
        "refs": [],
        "source_anchor": _coverage_anchor("source-a"),
    }
    potential_row: dict[str, JsonValue] = {
        "potential_operation_id": "op-a",
        "classification": "compiled",
        "action": "replace",
        "target": "section:1",
        "refs": ["t000001:2020-01-01:section:1"],
        "source_anchor": _coverage_anchor("source-a"),
    }
    source_root = set_root(
        TRACE_SOURCE_UNIT_COVERAGE_DOMAIN,
        [leaf_hash(TRACE_SOURCE_UNIT_COVERAGE_DOMAIN, source_row)],
    )
    potential_root = set_root(
        TRACE_POTENTIAL_OPERATION_COVERAGE_DOMAIN,
        [leaf_hash(TRACE_POTENTIAL_OPERATION_COVERAGE_DOMAIN, potential_row)],
    )
    coverage_root = leaf_hash(
        TRACE_COVERAGE_DOMAIN,
        {
            "source_unit_coverage": source_root,
            "potential_operation_coverage": potential_root,
        },
    )
    return replace(
        base,
        transition_rows=(transition,),
        require_source_anchors=False,
        source_unit_coverage_rows=(source_row,),
        potential_operation_coverage_rows=(potential_row,),
        expected_transition_root=transition_root,
        expected_source_unit_coverage_root=source_root,
        expected_potential_operation_coverage_root=potential_root,
        expected_coverage_root=coverage_root,
    )


def test_coverage_attribution_links_are_folded_and_rooted() -> None:
    result = check_certified_trace(_with_valid_coverage())

    assert result.status is TraceCheckStatus.VALID
    assert result.source_unit_coverage_root is not None
    assert result.potential_operation_coverage_root is not None
    assert result.coverage_root is not None


def test_compiled_potential_operation_without_transition_is_typed() -> None:
    valid = _with_valid_coverage()
    row = dict(valid.potential_operation_coverage_rows[0])
    row["refs"] = []
    result = check_certified_trace(
        replace(valid, potential_operation_coverage_rows=(row,))
    )

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.COVERAGE_COMPILED_WITHOUT_TRANSITION)


def test_coverage_unknown_transition_ref_is_typed() -> None:
    valid = _with_valid_coverage()
    row = dict(valid.potential_operation_coverage_rows[0])
    row["refs"] = ["t999999:2020-01-01:section:1"]
    result = check_certified_trace(
        replace(valid, potential_operation_coverage_rows=(row,))
    )

    assert result.status is TraceCheckStatus.INVALID
    assert result.has_code(TraceViolationCode.COVERAGE_LINK_MISMATCH)
