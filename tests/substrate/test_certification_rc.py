from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import cast

from lawvm.substrate.canonical_json import JsonValue, wrap_row
from lawvm.substrate.certification_rc import (
    SCHEMA_DIAGNOSTIC_REGISTRY_RC0,
    SCHEMA_DISPOSITION_MATRIX_RC0,
    SCHEMA_RESIDUAL_DISPOSITION_RC0,
    SCHEMA_RESIDUAL_HEAD_MAP_RC0,
    SCHEMA_RESIDUAL_UNIVERSE_RC0,
    CertificationTrustAnchorRC0,
    PolicyBindingsRC0,
    ResidualDispositionRC0,
    ResidualEffectRC0,
    ResidualFactRC0,
    ResidualVerificationCodeRC0,
    ResidualVerificationResultRC0,
    ResidualVerificationStatusRC0,
    verify_residual_dispositions,
)
from lawvm.substrate.roots import leaf_hash, map_root, set_root


def _row(body: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    return wrap_row(body)


def _proof(
    *,
    code: str = "TEST.BLOCKER",
    registered_codes: tuple[str, ...] = ("TEST.BLOCKER",),
    matrix_effect: ResidualEffectRC0 = ResidualEffectRC0.BLOCKS,
    cached_effect: ResidualEffectRC0 | None = None,
    evaluation_head: str | None = None,
    state: str = "open",
    resolving_proof_ids: tuple[str, ...] = (),
) -> tuple[
    tuple[Mapping[str, JsonValue], ...],
    dict[str, str],
    CertificationTrustAnchorRC0,
]:
    registry_body: dict[str, JsonValue] = {
        "schema": SCHEMA_DIAGNOSTIC_REGISTRY_RC0,
        "codes": list(registered_codes),
    }
    registry_root = leaf_hash("diagnostic_registry_rc0", registry_body)
    matrix_body: dict[str, JsonValue] = {
        "schema": SCHEMA_DISPOSITION_MATRIX_RC0,
        "effects": {
            registered: matrix_effect.value for registered in registered_codes
        },
    }
    matrix_root = leaf_hash("disposition_matrix_rc0", matrix_body)
    bindings = PolicyBindingsRC0(
        diagnostic_registry_root=registry_root,
        profile_manifest_root=None,
        disposition_matrix_root=matrix_root,
        source_policy_root=None,
        selection_profile_root=None,
    )
    bindings_root = bindings.policy_bindings_root
    bindings_body = bindings.to_canonical_dict()

    provisional_fact = ResidualFactRC0(
        code=code,
        subject_id="subject:1",
        detail_hash="sha256:detail",
        origin_ref="source:1",
        residual_id="",
    )
    fact = dataclasses.replace(
        provisional_fact, residual_id=provisional_fact.computed_residual_id
    )
    fact_body = fact.identity_body()
    fact_body["residual_id"] = fact.residual_id

    provisional_disposition = ResidualDispositionRC0(
        residual_id=fact.residual_id,
        policy_bindings_root=bindings_root,
        evaluation_head=evaluation_head or bindings_root,
        cached_effect=cached_effect or matrix_effect,
        state=state,
        resolving_proof_ids=resolving_proof_ids,
        supersedes_id=None,
        disposition_id="",
    )
    disposition = dataclasses.replace(
        provisional_disposition,
        disposition_id=provisional_disposition.computed_disposition_id,
    )
    disposition_body = disposition.identity_body()
    disposition_body["disposition_id"] = disposition.disposition_id

    current_heads = {fact.residual_id: disposition.disposition_id}
    fact_root = set_root("residual_fact_root_rc0", [fact.residual_id])
    disposition_root = set_root(
        "residual_disposition_root_rc0", [disposition.disposition_id]
    )
    current_head_root = map_root(
        "residual_current_head_map_root_rc0", current_heads
    )
    evaluation_head_root = set_root(
        "residual_evaluation_head_rc0", [disposition.evaluation_head]
    )
    head_body: dict[str, JsonValue] = {
        "schema": SCHEMA_RESIDUAL_HEAD_MAP_RC0,
        "current_heads": current_heads,
    }
    universe_body: dict[str, JsonValue] = {
        "schema": SCHEMA_RESIDUAL_UNIVERSE_RC0,
        "fact_root": fact_root,
        "disposition_root": disposition_root,
        "current_head_map_root": current_head_root,
        "evaluation_head_root": evaluation_head_root,
    }
    roots = {
        "residual_fact_root_rc0": fact_root,
        "residual_disposition_root_rc0": disposition_root,
        "residual_current_head_map_root_rc0": current_head_root,
        "residual_evaluation_head_root_rc0": evaluation_head_root,
        "diagnostic_registry_root_rc0": registry_root,
        "disposition_matrix_root_rc0": matrix_root,
        "policy_bindings_root_rc0": bindings_root,
    }
    rows = (
        _row(fact_body),
        _row(disposition_body),
        _row(head_body),
        _row(universe_body),
        _row(registry_body),
        _row(matrix_body),
        _row(bindings_body),
    )
    return rows, roots, CertificationTrustAnchorRC0(
        expected_policy_bindings_root=bindings_root,
        expected_residual_fact_root=fact_root,
    )


def _body(row: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
    return cast("Mapping[str, JsonValue]", row["object"])


def _verify(
    *,
    proof_rows: tuple[Mapping[str, JsonValue], ...],
    manifest_roots: Mapping[str, str],
    trust_anchor: CertificationTrustAnchorRC0,
) -> ResidualVerificationResultRC0:
    return verify_residual_dispositions(
        proof_rows=proof_rows,
        manifest_roots=manifest_roots,
        trust_anchor=trust_anchor,
        available_origin_refs=frozenset({"source:1"}),
    )


def _replace_schema_body(
    rows: tuple[Mapping[str, JsonValue], ...],
    schema: str,
    body: Mapping[str, JsonValue],
) -> tuple[Mapping[str, JsonValue], ...]:
    return tuple(
        _row(body) if _body(row).get("schema") == schema else row
        for row in rows
    )


def test_exact_blocker_is_independently_verified() -> None:
    rows, roots, anchor = _proof()
    result = _verify(
        proof_rows=rows, manifest_roots=roots, trust_anchor=anchor
    )
    assert result.verification_status is ResidualVerificationStatusRC0.VERIFIED_BLOCKED
    assert result.issues == ()


def test_unresolved_fact_origin_is_not_computed() -> None:
    rows, roots, anchor = _proof()
    result = verify_residual_dispositions(
        proof_rows=rows,
        manifest_roots=roots,
        trust_anchor=anchor,
        available_origin_refs=frozenset(),
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.FACT_ORIGIN_UNRESOLVED
        for issue in result.issues
    )


def test_set_row_permutation_does_not_change_result() -> None:
    rows, roots, anchor = _proof()
    result = _verify(
        proof_rows=tuple(reversed(rows)),
        manifest_roots=roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.VERIFIED_BLOCKED


def test_duplicate_fact_identity_fails_typed_instead_of_crashing() -> None:
    rows, roots, anchor = _proof()
    fact_row = next(
        row
        for row in rows
        if _body(row).get("schema") == "lawvm.residual_fact.rc0"
    )
    result = _verify(
        proof_rows=rows + (fact_row,),
        manifest_roots=roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.DUPLICATE_ID
        for issue in result.issues
    )


def test_malformed_identity_fails_typed_instead_of_crashing() -> None:
    rows, roots, anchor = _proof()
    fact = dict(
        next(
            _body(row)
            for row in rows
            if _body(row).get("schema") == "lawvm.residual_fact.rc0"
        )
    )
    fact["residual_id"] = "not-a-hash"
    changed = _replace_schema_body(rows, "lawvm.residual_fact.rc0", fact)
    result = _verify(
        proof_rows=changed,
        manifest_roots=roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.MALFORMED_ROW
        for issue in result.issues
    )


def test_pack_chosen_policy_cannot_replace_checker_anchor() -> None:
    rows, roots, _anchor = _proof()
    result = _verify(
        proof_rows=rows,
        manifest_roots=roots,
        trust_anchor=CertificationTrustAnchorRC0(
            expected_policy_bindings_root="sha256:other-policy",
            expected_residual_fact_root=roots["residual_fact_root_rc0"],
        ),
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.TRUST_ANCHOR_MISMATCH
        for issue in result.issues
    )


def test_coherently_rerooted_blocker_deletion_cannot_replace_fact_anchor() -> None:
    rows, roots, anchor = _proof()
    empty_fact_root = set_root("residual_fact_root_rc0", [])
    empty_disposition_root = set_root("residual_disposition_root_rc0", [])
    empty_head_root = map_root("residual_current_head_map_root_rc0", {})
    empty_evaluation_root = set_root("residual_evaluation_head_rc0", [])
    deleted = tuple(
        row
        for row in rows
        if _body(row).get("schema")
        not in {
            "lawvm.residual_fact.rc0",
            SCHEMA_RESIDUAL_DISPOSITION_RC0,
        }
    )
    deleted = _replace_schema_body(
        deleted,
        SCHEMA_RESIDUAL_HEAD_MAP_RC0,
        {
            "schema": SCHEMA_RESIDUAL_HEAD_MAP_RC0,
            "current_heads": {},
        },
    )
    deleted = _replace_schema_body(
        deleted,
        SCHEMA_RESIDUAL_UNIVERSE_RC0,
        {
            "schema": SCHEMA_RESIDUAL_UNIVERSE_RC0,
            "fact_root": empty_fact_root,
            "disposition_root": empty_disposition_root,
            "current_head_map_root": empty_head_root,
            "evaluation_head_root": empty_evaluation_root,
        },
    )
    rerooted = dict(roots)
    rerooted.update(
        {
            "residual_fact_root_rc0": empty_fact_root,
            "residual_disposition_root_rc0": empty_disposition_root,
            "residual_current_head_map_root_rc0": empty_head_root,
            "residual_evaluation_head_root_rc0": empty_evaluation_root,
        }
    )

    result = _verify(
        proof_rows=deleted,
        manifest_roots=rerooted,
        trust_anchor=anchor,
    )

    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.TRUST_ANCHOR_MISMATCH
        and issue.subject == "residual_fact_root_rc0"
        for issue in result.issues
    )


def test_missing_any_committed_policy_root_is_not_computed() -> None:
    rows, roots, anchor = _proof()
    for root_name in (
        "diagnostic_registry_root_rc0",
        "disposition_matrix_root_rc0",
        "policy_bindings_root_rc0",
    ):
        incomplete = dict(roots)
        del incomplete[root_name]
        result = _verify(
            proof_rows=rows, manifest_roots=incomplete, trust_anchor=anchor
        )
        assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
        assert any(issue.subject == root_name for issue in result.issues)


def test_absent_policy_owner_cannot_be_replaced_with_fabricated_root() -> None:
    rows, roots, anchor = _proof()
    fabricated = dict(roots)
    fabricated["selection_profile_root_rc0"] = "sha256:fabricated"
    result = _verify(
        proof_rows=rows,
        manifest_roots=fabricated,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.subject == "selection_profile_root_rc0"
        for issue in result.issues
    )


def test_missing_disposition_is_not_mislabeled_blocked() -> None:
    rows, roots, anchor = _proof()
    without_disposition = tuple(
        row
        for row in rows
        if _body(row).get("schema") != SCHEMA_RESIDUAL_DISPOSITION_RC0
    )
    result = _verify(
        proof_rows=without_disposition,
        manifest_roots=roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED


def test_surplus_disposition_is_not_computed() -> None:
    rows, roots, anchor = _proof()
    bindings_root = anchor.expected_policy_bindings_root
    seed = ResidualDispositionRC0(
        residual_id="sha256:absent-fact",
        policy_bindings_root=bindings_root,
        evaluation_head=bindings_root,
        cached_effect=ResidualEffectRC0.BLOCKS,
        state="open",
        resolving_proof_ids=(),
        supersedes_id=None,
        disposition_id="",
    )
    surplus = dataclasses.replace(seed, disposition_id=seed.computed_disposition_id)
    surplus_body = surplus.identity_body()
    surplus_body["disposition_id"] = surplus.disposition_id
    original_id = next(
        cast("str", _body(row).get("disposition_id"))
        for row in rows
        if _body(row).get("schema") == SCHEMA_RESIDUAL_DISPOSITION_RC0
    )
    disposition_root = set_root(
        "residual_disposition_root_rc0",
        [original_id, surplus.disposition_id],
    )
    universe = dict(
        next(
            _body(row)
            for row in rows
            if _body(row).get("schema") == SCHEMA_RESIDUAL_UNIVERSE_RC0
        )
    )
    universe["disposition_root"] = disposition_root
    changed = _replace_schema_body(
        rows, SCHEMA_RESIDUAL_UNIVERSE_RC0, universe
    ) + (_row(surplus_body),)
    changed_roots = dict(roots)
    changed_roots["residual_disposition_root_rc0"] = disposition_root

    result = _verify(
        proof_rows=changed,
        manifest_roots=changed_roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.FACT_DISPOSITION_MISMATCH
        for issue in result.issues
    )


def test_two_unsuperseded_current_dispositions_are_contradictory() -> None:
    rows, roots, anchor = _proof()
    original = next(
        _body(row)
        for row in rows
        if _body(row).get("schema") == SCHEMA_RESIDUAL_DISPOSITION_RC0
    )
    seed = ResidualDispositionRC0(
        residual_id=cast("str", original["residual_id"]),
        policy_bindings_root=anchor.expected_policy_bindings_root,
        evaluation_head=anchor.expected_policy_bindings_root,
        cached_effect=ResidualEffectRC0.PERMITS,
        state="open",
        resolving_proof_ids=(),
        supersedes_id=None,
        disposition_id="",
    )
    # A distinct canonical body with no supersession produces a second head.
    second_body = seed.identity_body()
    second = dataclasses.replace(seed, disposition_id=seed.computed_disposition_id)
    second_body["disposition_id"] = second.disposition_id
    original_id = cast("str", original["disposition_id"])
    disposition_root = set_root(
        "residual_disposition_root_rc0",
        [original_id, second.disposition_id],
    )
    universe = dict(
        next(
            _body(row)
            for row in rows
            if _body(row).get("schema") == SCHEMA_RESIDUAL_UNIVERSE_RC0
        )
    )
    universe["disposition_root"] = disposition_root
    changed = _replace_schema_body(
        rows, SCHEMA_RESIDUAL_UNIVERSE_RC0, universe
    ) + (_row(second_body),)
    changed_roots = dict(roots)
    changed_roots["residual_disposition_root_rc0"] = disposition_root
    result = _verify(
        proof_rows=changed,
        manifest_roots=changed_roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.CURRENT_HEAD_INVALID
        for issue in result.issues
    )


def test_self_supersession_cycle_is_rejected() -> None:
    rows, roots, anchor = _proof()
    original = dict(
        next(
            _body(row)
            for row in rows
            if _body(row).get("schema") == SCHEMA_RESIDUAL_DISPOSITION_RC0
        )
    )
    original["supersedes_id"] = original["disposition_id"]
    changed = _replace_schema_body(
        rows, SCHEMA_RESIDUAL_DISPOSITION_RC0, original
    )
    result = _verify(
        proof_rows=changed,
        manifest_roots=roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.SUPERSESSION_INVALID
        for issue in result.issues
    )


def test_disconnected_two_cycle_is_not_hidden_by_valid_head() -> None:
    rows, roots, anchor = _proof()
    original = next(
        _body(row)
        for row in rows
        if _body(row).get("schema") == SCHEMA_RESIDUAL_DISPOSITION_RC0
    )
    residual_id = cast("str", original["residual_id"])

    def cycle_body(disposition_id: str, supersedes_id: str) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_RESIDUAL_DISPOSITION_RC0,
            "residual_id": residual_id,
            "policy_bindings_root": anchor.expected_policy_bindings_root,
            "evaluation_head": anchor.expected_policy_bindings_root,
            "cached_effect": "blocks",
            "state": "open",
            "resolving_proof_ids": [],
            "supersedes_id": supersedes_id,
            "disposition_id": disposition_id,
        }

    first_id = "sha256:cycle-a"
    second_id = "sha256:cycle-b"
    original_id = cast("str", original["disposition_id"])
    disposition_root = set_root(
        "residual_disposition_root_rc0",
        [original_id, first_id, second_id],
    )
    universe = dict(
        next(
            _body(row)
            for row in rows
            if _body(row).get("schema") == SCHEMA_RESIDUAL_UNIVERSE_RC0
        )
    )
    universe["disposition_root"] = disposition_root
    changed = _replace_schema_body(
        rows, SCHEMA_RESIDUAL_UNIVERSE_RC0, universe
    ) + (
        _row(cycle_body(first_id, second_id)),
        _row(cycle_body(second_id, first_id)),
    )
    changed_roots = dict(roots)
    changed_roots["residual_disposition_root_rc0"] = disposition_root
    result = _verify(
        proof_rows=changed,
        manifest_roots=changed_roots,
        trust_anchor=anchor,
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.SUPERSESSION_INVALID
        for issue in result.issues
    )


def test_stale_evaluation_head_is_not_computed() -> None:
    rows, roots, anchor = _proof(evaluation_head="sha256:old-policy")
    result = _verify(
        proof_rows=rows, manifest_roots=roots, trust_anchor=anchor
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.STALE_EVALUATION_HEAD
        for issue in result.issues
    )


def test_cached_effect_cannot_override_trusted_matrix() -> None:
    rows, roots, anchor = _proof(cached_effect=ResidualEffectRC0.PERMITS)
    result = _verify(
        proof_rows=rows, manifest_roots=roots, trust_anchor=anchor
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.CACHED_EFFECT_MISMATCH
        for issue in result.issues
    )


def test_unknown_code_under_trusted_registry_fails_closed_to_blocker() -> None:
    rows, roots, anchor = _proof(
        code="TEST.UNKNOWN",
        registered_codes=("TEST.KNOWN",),
        matrix_effect=ResidualEffectRC0.PERMITS,
        cached_effect=ResidualEffectRC0.BLOCKS,
    )
    result = _verify(
        proof_rows=rows, manifest_roots=roots, trust_anchor=anchor
    )
    assert result.verification_status is ResidualVerificationStatusRC0.VERIFIED_BLOCKED


def test_nonblocking_residual_universe_does_not_claim_clean() -> None:
    rows, roots, anchor = _proof(matrix_effect=ResidualEffectRC0.QUALIFIES)
    result = _verify(
        proof_rows=rows, manifest_roots=roots, trust_anchor=anchor
    )
    assert result.verification_status is ResidualVerificationStatusRC0.VERIFIED_NO_BLOCKER


def test_resolved_disposition_without_independent_proof_is_not_computed() -> None:
    rows, roots, anchor = _proof(
        state="resolved", resolving_proof_ids=("sha256:claimed-proof",)
    )
    result = _verify(
        proof_rows=rows, manifest_roots=roots, trust_anchor=anchor
    )
    assert result.verification_status is ResidualVerificationStatusRC0.NOT_COMPUTED
    assert any(
        issue.code is ResidualVerificationCodeRC0.RESOLUTION_PROOF_UNVERIFIED
        for issue in result.issues
    )
