"""Tests for the EXPERIMENTAL one-statute certificate bundle writer.

Unit tests exercise the frozen §3.1.1 root constructors, the §5.2 status
algebra, and the §5.5 certification-status mapping synthetically. The
real-corpus tests build a bundle for 482/2024 (fixed-term with extension)
and are skipped when data/finlex.farchive is absent.

The bundle is a schema-pressure fixture. Independent trace and envelope
checker models are retained under ``tests/fixtures/certificate_checker_model``
as test evidence; they remain separate from the writer's ``verify_bundle``
self-check. Real-artifact tests check committed roots and fault dispositions,
not a public certificate or a public ``VALID_*`` claim.
"""

import dataclasses
import filecmp
import json
import shutil
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.api.domain import check_state_payload_status_relations
from lawvm.core.certified_transition import certified_tree_transitions_from_receipt
from lawvm.core.effect_lifecycle import legal_address_wire
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
    StructuralAction,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.write_receipt import WriteReceipt
from lawvm.provision_state_response import unsupported_jurisdiction_payload
from lawvm.timeline_integrity import TimelineBreak
from lawvm.tools.certificate_bundle import (
    CERTIFICATE_ROOT_PROFILE,
    D_CERT_ROOT,
    D_FINDING_LEDGER,
    D_POLICY_BINDINGS,
    D_PROJECTION_ROOT,
    D_PROJECTION_SEAM,
    D_RESIDUAL_LEDGER,
    PROFILE_ID,
    RECEIPT_TRANSITION_DIVERGENCE_CODE,
    SEAM_HASH_EXCLUDED_MEMBERS,
    SOURCE_ANCHOR_UNAVAILABLE_CODE,
    BundleSelfCheckError,
    BundleSpecError,
    build_diagnostic_registry_rows,
    build_disposition_matrix,
    build_policy_bindings,
    canonical_json_bytes,
    certification_status_for_row,
    check_seam_row_state_payload,
    compute_certificate_status,
    cross_check_transitions_against_receipts,
    residual_effect,
    _lo_op_trace_lookups,
    _receipt_footprint_hashes_align_with_covering_state,
    disposition_matrix_root,
    leaf_hash,
    list_root,
    policy_bindings_root,
    projection_hash_view,
    projection_payload_hash,
    _projection_status_matches_bundle_ledger,
    seam_payload_derived_state_hash,
    set_root,
    verify_bundle,
)
from lawvm.tools.provision_state import build_provision_state_response
from tests.fixtures.certificate_checker_model.trace_checker import (
    TraceCheckInput,
    TraceCheckStatus,
    check_certified_trace,
)
from tests.fixtures.certificate_checker_model.certificate_checker import (
    CertificateEnvelopeCheckStatus,
    CertificateEnvelopeViolationCode,
    check_certificate_bundle,
)
from tests.fixtures.certificate_checker_model import (
    certificate_checker as substrate_certificate_checker,
)

_CORPUS = resolve_farchive_path("finlex.farchive")[0]
_corpus_skip = pytest.mark.skipif(
    not _CORPUS.exists(),
    reason="data/finlex.farchive not present; skipping real-corpus bundle tests",
)


def test_experimental_checker_exports_are_retired_and_l0_l1_remain() -> None:
    import lawvm.substrate as substrate
    import lawvm.substrate.checker as checker

    retired_exports = (
        "TRACE_SCHEMA_V0",
        "TRACE_SCHEMA_V1",
        "TraceCheckInput",
        "TraceCheckResult",
        "TraceCheckStatus",
        "TraceViolation",
        "TraceViolationCode",
        "check_certified_trace",
        "CertificateEnvelopeCheckResult",
        "CertificateEnvelopeCheckStatus",
        "CertificateEnvelopeViolation",
        "CertificateEnvelopeViolationCode",
        "check_certificate_bundle",
    )

    for module in (substrate, checker):
        for name in retired_exports:
            assert not hasattr(module, name), (module.__name__, name)

    for name in ("CheckLevel", "Checker", "CheckerVerdict", "check_pack"):
        assert getattr(checker, name).__module__ == "lawvm.substrate.checker"

JsonObj = dict[str, Any]

# ---------------------------------------------------------------------------
# §3.1.1 root constructors
# ---------------------------------------------------------------------------


def test_leaf_hash_is_domain_tagged() -> None:
    obj = {"a": 1}
    assert leaf_hash("lawvm.x.v0", obj) != leaf_hash("lawvm.y.v0", obj)
    assert leaf_hash("lawvm.x.v0", obj).startswith("sha256:")


def test_canonical_json_is_sorted_ascii_compact() -> None:
    assert canonical_json_bytes({"b": "ä", "a": 1}) == b'{"a":1,"b":"\\u00e4"}'


@pytest.mark.parametrize("value", (float("nan"), float("inf"), float("-inf")))
def test_bundle_canonical_json_refuses_nonfinite_numbers(value: float) -> None:
    with pytest.raises(ValueError):
        canonical_json_bytes({"value": value})


def test_empty_list_and_set_roots_differ_per_domain_and_constructor() -> None:
    # §3.1.1: empty root = constructor over []; list vs set of the same
    # domain still differ; domains separate.
    assert list_root("lawvm.x.v0", []) != set_root("lawvm.x.v0", [])
    assert set_root("lawvm.x.v0", []) != set_root("lawvm.y.v0", [])


def test_set_root_orders_and_list_root_preserves_order() -> None:
    a = leaf_hash("lawvm.x.v0", 1)
    b = leaf_hash("lawvm.x.v0", 2)
    assert set_root("lawvm.x.v0", [a, b]) == set_root("lawvm.x.v0", [b, a])
    assert list_root("lawvm.x.v0", [a, b]) != list_root("lawvm.x.v0", [b, a])


def test_duplicate_leaves_forbidden() -> None:
    a = leaf_hash("lawvm.x.v0", 1)
    with pytest.raises(BundleSpecError):
        set_root("lawvm.x.v0", [a, a])
    with pytest.raises(BundleSpecError):
        list_root("lawvm.x.v0", [a, a])


# ---------------------------------------------------------------------------
# §3.4 projection-hash run-provenance normalization
# ---------------------------------------------------------------------------


def _seam_payloadish(engine: JsonObj) -> JsonObj:
    return {
        "schema": "lawvm.provision_state.v1",
        "provision_status": "selected",
        "statute_id": "482/2024",
        "hashes": {"derived_state_hash": "abc", "content_hash": "def"},
        "engine": engine,
    }


def test_projection_hash_invariant_to_engine_provenance() -> None:
    # §3.4: a commit/dirty-state change in the engine block MUST NOT move
    # the projection leaf hash (and hence certificate_root).
    clean = _seam_payloadish(
        {"producer": "lawvm", "git_commit": "a" * 40, "git_dirty": "false", "repository": "LawVM"}
    )
    dirty = _seam_payloadish(
        {"producer": "lawvm", "git_commit": "b" * 40, "git_dirty": "true", "repository": "wt"}
    )
    assert projection_payload_hash(clean, SEAM_HASH_EXCLUDED_MEMBERS) == projection_payload_hash(
        dirty, SEAM_HASH_EXCLUDED_MEMBERS
    )


def test_projection_hash_sensitive_to_semantic_members() -> None:
    payload = _seam_payloadish({"git_commit": "a" * 40})
    changed = dict(payload, provision_status="expired")
    assert projection_payload_hash(payload, SEAM_HASH_EXCLUDED_MEMBERS) != projection_payload_hash(
        changed, SEAM_HASH_EXCLUDED_MEMBERS
    )


def test_projection_hash_view_drops_only_excluded_members() -> None:
    payload = _seam_payloadish({"git_commit": "a" * 40})
    view = projection_hash_view(payload, SEAM_HASH_EXCLUDED_MEMBERS)
    assert "engine" not in view
    assert set(view) == set(payload) - {"engine"}
    # The view is a hash input only; the original payload keeps the engine
    # block visible (§3.4: provenance stays in the artifact, not the hash).
    assert "engine" in payload


# ---------------------------------------------------------------------------
# §5.2 status algebra and §5.5 certification mapping (synthetic)
# ---------------------------------------------------------------------------


def _residual(
    effect: str,
    *,
    code: str = "TIME.TRIGGER_COVERAGE_INCOMPLETE",
    **scope: object,
) -> JsonObj:
    return {
        "diagnostic_code": code,
        "kind": "manual_frontier",
        "profile_effect": {PROFILE_ID: effect},
        "scope": {"address": scope.get("address"), "date_range": scope.get("date_range", [None, None])},
    }


_REGISTERED = frozenset({"TIME.TRIGGER_COVERAGE_INCOMPLETE", SOURCE_ANCHOR_UNAVAILABLE_CODE})


def test_status_algebra_blocking_residue_blocks() -> None:
    assert (
        compute_certificate_status(
            residual_rows=[_residual("blocks")],
            certification_statuses=["confirmed"],
            registered_codes=_REGISTERED,
        )
        == "blocked"
    )


def test_status_algebra_qualifying_row_qualifies() -> None:
    assert (
        compute_certificate_status(
            residual_rows=[_residual("qualifies")],
            certification_statuses=["confirmed", "qualified"],
            registered_codes=_REGISTERED,
        )
        == "qualified"
    )


def test_status_algebra_clean_without_blocking_or_qualifying_rows() -> None:
    assert (
        compute_certificate_status(
            residual_rows=[_residual("permits")],
            certification_statuses=["confirmed", "confirmed"],
            registered_codes=_REGISTERED,
        )
        == "clean"
    )


def test_status_algebra_unregistered_code_forces_blocked() -> None:
    assert (
        compute_certificate_status(
            residual_rows=[_residual("permits", code="NOT.REGISTERED")],
            certification_statuses=["confirmed"],
            registered_codes=_REGISTERED,
        )
        == "blocked"
    )


def test_status_algebra_blocked_or_unknown_row_blocks() -> None:
    for status in ("blocked", "unknown"):
        assert (
            compute_certificate_status(
                residual_rows=[],
                certification_statuses=["confirmed", status],
                registered_codes=_REGISTERED,
            )
            == "blocked"
        )


def test_status_algebra_missing_required_artifact_blocks() -> None:
    assert (
        compute_certificate_status(
            residual_rows=[],
            certification_statuses=["confirmed"],
            registered_codes=_REGISTERED,
            required_artifacts_present=False,
        )
        == "blocked"
    )


def test_certification_mapping_core_statuses() -> None:
    def status_for(seam_status: str) -> str:
        return certification_status_for_row(
            seam_status,
            row_address="section:1",
            row_interval=("2020-01-01", None),
            residual_rows=[],
        )

    assert status_for("selected") == "confirmed"
    assert status_for("absent") == "confirmed"
    assert status_for("expired") == "qualified"
    assert status_for("expiry_unverified") == "blocked"
    assert status_for("address_not_found") == "blocked"
    assert status_for("ambiguous_equal_rank") == "blocked"
    assert status_for("unsupported_jurisdiction") == "not_applicable"


def test_certification_mapping_qualifying_residual_overrides_selected_only() -> None:
    qualifying = [
        _residual("qualifies", address="section:1", date_range=["2020-01-01", None]),
    ]
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:1",
            row_interval=("2020-06-01", "2021-01-01"),
            residual_rows=qualifying,
        )
        == "qualified"
    )
    endpoint_qualifying = [
        _residual(
            "qualifies",
            address="section:1",
            date_range=["2021-01-01", None],
        )
    ]
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:1",
            row_interval=("2020-01-01", "2021-01-01"),
            residual_rows=endpoint_qualifying,
        )
        == "confirmed"
    )
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:1",
            row_interval=("2020-01-01", "2021-01-01"),
            residual_rows=endpoint_qualifying,
            row_interval_terminal_closed=True,
        )
        == "qualified"
    )
    # Address scoping: a residual on another address does not qualify the row.
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:2",
            row_interval=("2020-06-01", "2021-01-01"),
            residual_rows=qualifying,
        )
        == "confirmed"
    )
    # The §5.5 terminal interval is closed; when time_scope.to equals the last
    # boundary, [d, d] is a one-date interval rather than an empty range.
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:1",
            row_interval=("2020-01-01", "2020-01-01"),
            residual_rows=qualifying,
            row_interval_terminal_closed=True,
        )
        == "qualified"
    )
    # Temporal scoping: a residual entirely after the row interval does not.
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:1",
            row_interval=("2019-01-01", "2019-06-01"),
            residual_rows=qualifying,
        )
        == "confirmed"
    )
    # §5.5: until the §7.2 verifier independently derives the bound, expired
    # is inclusion-verified/qualified rather than a confirmed negative state.
    assert (
        certification_status_for_row(
            "expired",
            row_address="section:1",
            row_interval=("2020-06-01", None),
            residual_rows=qualifying,
        )
        == "qualified"
    )


# ---------------------------------------------------------------------------
# §3.5 diagnostic registry manifest rows
# ---------------------------------------------------------------------------


def test_registry_rows_shape_and_invariants() -> None:
    rows = build_diagnostic_registry_rows({"allows_estimated_dates": True})
    by_code = {r["code"]: r for r in rows}
    required_keys = {
        "code",
        "canonical_semantic_code",
        "deprecated_aliases",
        "introduced_in",
        "deprecated_in",
        "role",
        "allowed_residual_kinds",
        "profile_disposition",
        "jurisdiction_scope",
        "doctrine_scope",
        "surface_language",
        "surface_lexemes",
    }
    for row in rows:
        assert required_keys <= set(row), row["code"]
        assert row["role"] in ("observation", "obligation", "violation")
        assert row["profile_disposition"][PROFILE_ID] in ("blocks", "qualifies", "permits")
    # Typed fixed-term blocking codes map to kind=expiry_unverified (§5.4).
    assert by_code["TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE"]["allowed_residual_kinds"] == [
        "expiry_unverified"
    ]
    assert by_code["TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE"]["profile_disposition"][PROFILE_ID] == "blocks"
    # Non-expiry validity prose is an observation, never expiry_unverified.
    assert (
        "expiry_unverified"
        not in by_code["TEMPORAL.NON_EXPIRY_VALIDITY_TEXT_SUPPRESSED"]["allowed_residual_kinds"]
    )
    # §11.3 alias migration metadata survives on the renamed code.
    assert by_code["TEMPORAL.NON_EXPIRY_VALIDITY_TEXT_SUPPRESSED"]["deprecated_aliases"] == [
        "TEMPORAL.NON_VALIDITY_VOIMASSA_SUPPRESSED"
    ]
    # The writer-local anchor-gap code is registered and qualifies.
    anchor_row = by_code[SOURCE_ANCHOR_UNAVAILABLE_CODE]
    assert anchor_row["allowed_residual_kinds"] == ["source_anchor_unavailable"]
    assert anchor_row["profile_disposition"][PROFILE_ID] == "qualifies"
    # Profile channel gate softens the gated code's disposition.
    assert by_code["TIME.ESTIMATED_EFFECTIVE_DATE"]["profile_disposition"][PROFILE_ID] == "qualifies"
    ungated = build_diagnostic_registry_rows({"allows_estimated_dates": False})
    ungated_by_code = {r["code"]: r for r in ungated}
    assert ungated_by_code["TIME.ESTIMATED_EFFECTIVE_DATE"]["profile_disposition"][PROFILE_ID] == "blocks"


# ---------------------------------------------------------------------------
# Independent checker policy disposition tests
# ---------------------------------------------------------------------------


def _pinned_policy_for_checker_tests() -> substrate_certificate_checker._PinnedDiagnosticPolicy:
    violations: list[substrate_certificate_checker.CertificateEnvelopeViolation] = []
    policy = substrate_certificate_checker._pin_diagnostic_policy(
        {"profile_id": "test.profile"},
        {
            "schema": "lawvm.diagnostic_registry.v0",
            "rows": [
                {
                    "code": "TEST.MANUAL_FRONTIER",
                    "allowed_residual_kinds": ["manual_frontier"],
                    "profile_disposition": {"test.profile": "blocks"},
                    "deprecated_aliases": [],
                }
            ],
        },
        {"profile": {"profile_id": "test.profile"}},
        violations,
    )
    assert violations == []
    assert policy is not None
    return policy


def test_independent_checker_uses_pinned_registry_for_residual_disposition() -> None:
    policy = _pinned_policy_for_checker_tests()
    violations: list[substrate_certificate_checker.CertificateEnvelopeViolation] = []
    substrate_certificate_checker._check_residual_summary(
        {
            "residual_summary": {
                "blocking_count": 0,
                "qualified_count": 0,
                "observation_count": 1,
                "frontier_count": 1,
                "by_kind": {"manual_frontier": 1},
            }
        },
        [
            {
                "diagnostic_code": "TEST.MANUAL_FRONTIER",
                "kind": "manual_frontier",
                "profile_effect": {"test.profile": "permits"},
                "finding_refs": [],
            }
        ],
        [],
        policy,
        violations,
    )
    assert any(
        item.code is CertificateEnvelopeViolationCode.PROFILE_DISPOSITION_MISMATCH
        for item in violations
    )


def test_independent_checker_rejects_unregistered_and_wrong_residual_kind() -> None:
    policy = _pinned_policy_for_checker_tests()
    violations: list[substrate_certificate_checker.CertificateEnvelopeViolation] = []
    substrate_certificate_checker._check_residual_summary(
        {
            "residual_summary": {
                "blocking_count": 2,
                "qualified_count": 0,
                "observation_count": 0,
                "frontier_count": 0,
                "by_kind": {"other": 2},
            }
        },
        [
            {
                "diagnostic_code": "TEST.MANUAL_FRONTIER",
                "kind": "other",
                "profile_effect": {"test.profile": "blocks"},
                "finding_refs": [],
            },
            {
                "diagnostic_code": "UNKNOWN.CODE",
                "kind": "other",
                "profile_effect": {"test.profile": "blocks"},
                "finding_refs": [],
            },
        ],
        [],
        policy,
        violations,
    )
    codes = {item.code for item in violations}
    assert CertificateEnvelopeViolationCode.RESIDUAL_KIND_MISMATCH in codes
    assert CertificateEnvelopeViolationCode.UNREGISTERED_DIAGNOSTIC in codes


# ---------------------------------------------------------------------------
# Seam-row shared-codec verification (synthetic statute; seam 0.4 draft —
# pending owner ratification, no ratification asserted by these tests)
# ---------------------------------------------------------------------------


def _mat_section(label: str, children: tuple[IRNode, ...]) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=children)


def _mat_subsection(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)


def _materialization_read_fixture(
    *, blocking: bool = False
) -> tuple[dict[LegalAddress, ProvisionTimeline], IRStatute]:
    """A composite-parent read whose resolution ATTEMPTS a whole-statute
    PIT materialization: a selected section timeline plus a later descendant
    subsection overlay. ``blocking`` adds a selected null-content version
    with no sealed write origin at an unrelated address, so absence
    admission fails and the bound account carries a blocking cause."""
    parent_address = LegalAddress(path=(("chapter", "1"), ("section", "7")))
    child_address = LegalAddress(path=(*parent_address.path, ("subsection", "2")))
    absent_address = LegalAddress(path=(("chapter", "1"), ("section", "8")))
    base_section = _mat_section(
        "7", (_mat_subsection("1", "base child 1"), _mat_subsection("2", "base child 2"))
    )
    base = IRStatute(
        statute_id="2000/1",
        title="Synthetic base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(base_section,)),
            ),
        ),
    )
    parent = _mat_section(
        "7",
        (_mat_subsection("1", "selected child 1"), _mat_subsection("2", "selected child 2")),
    )
    timelines: dict[LegalAddress, ProvisionTimeline] = {
        parent_address: ProvisionTimeline(
            address=parent_address,
            versions=[
                ProvisionVersion(
                    effective="2010-01-01",
                    enacted="2010-01-01",
                    content=parent,
                    content_hash=irnode_content_hash(parent),
                )
            ],
        ),
        child_address: ProvisionTimeline(
            address=child_address,
            versions=[
                ProvisionVersion(
                    effective="2015-01-01",
                    enacted="2015-01-01",
                    content=_mat_subsection("2", "later child 2"),
                )
            ],
        ),
    }
    if blocking:
        timelines[absent_address] = ProvisionTimeline(
            address=absent_address,
            versions=[
                ProvisionVersion(
                    effective="2012-01-01",
                    enacted="2012-01-01",
                    content=None,
                )
            ],
        )
    return timelines, base


def _materialization_seam_payload(
    *, blocking: bool = False, include_ir: bool = False
) -> JsonObj:
    timelines, base = _materialization_read_fixture(blocking=blocking)
    return build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:7",
        as_of="2016-01-01",
        base=base,
        include_ir=include_ir,
    )


def test_seam_row_codec_accepts_clean_materialization_payload() -> None:
    payload = _materialization_seam_payload()
    projection = payload["materialization_integrity"]
    assert projection["projection_schema"] == (
        "lawvm.materialization_integrity_projection.v1"
    )
    assert projection["blocking_status"] == "clean"
    check_seam_row_state_payload(payload)
    # Dynamic expectation: the recorded consumer hash recomputes from the
    # seam spec §3 preimage members exactly as emitted (never a pinned
    # literal — the cause-address codec may evolve under its own review).
    assert (
        seam_payload_derived_state_hash(payload)
        == payload["hashes"]["derived_state_hash"]
    )


def test_seam_row_codec_accepts_blocking_materialization_payload() -> None:
    payload = _materialization_seam_payload(blocking=True)
    assert payload["provision_status"] == "materialization_unverified"
    projection = payload["materialization_integrity"]
    assert projection["blocking_status"] == "blocking"
    assert projection["value_disposition"] == "withheld"
    assert projection["blocking_causes"]
    check_seam_row_state_payload(payload)
    assert (
        seam_payload_derived_state_hash(payload)
        == payload["hashes"]["derived_state_hash"]
    )


def test_seam_row_codec_refuses_structured_ir_on_a_refusal_row() -> None:
    # Structured IR is a separately served state value deliberately outside
    # the seam spec §3 preimage: a blocking row given the selected row's ir
    # keeps a coherent recorded hash, so the shared codec must refuse the
    # member itself — while the honest producer refusal (ir=null under
    # include_ir) stays admitted.
    selected = _materialization_seam_payload(include_ir=True)
    assert selected["provision_status"] == "selected"
    assert selected["ir"] is not None
    blocking = _materialization_seam_payload(blocking=True, include_ir=True)
    assert blocking["provision_status"] == "materialization_unverified"
    assert "ir" in blocking and blocking["ir"] is None
    check_seam_row_state_payload(blocking)
    blocking["ir"] = selected["ir"]
    assert (
        seam_payload_derived_state_hash(blocking)
        == blocking["hashes"]["derived_state_hash"]
    )
    with pytest.raises(
        BundleSelfCheckError, match="must not carry a structured ir value"
    ):
        check_seam_row_state_payload(blocking)


def test_bundle_state_codec_and_hash_encoder_refuse_nonfinite_numbers() -> None:
    payload = _materialization_seam_payload()
    payload["query"]["territory"] = float("nan")
    with pytest.raises(ValueError):
        seam_payload_derived_state_hash(payload)
    with pytest.raises(BundleSelfCheckError, match="numbers must be finite"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_tampered_value_disposition() -> None:
    # A selected row relabelled as carrying NO value is refused by the shared
    # codec's closed CLEAN-state relation itself (no hash recompute needed:
    # no_value never serves selected).
    payload = _materialization_seam_payload()
    assert payload["provision_status"] == "selected"
    assert payload["materialization_integrity"]["value_disposition"] == "substituted"
    payload["materialization_integrity"]["value_disposition"] = "no_value"
    with pytest.raises(BundleSelfCheckError, match="must never serve status"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_codec_coherent_disposition_swap() -> None:
    # A tamper that stays inside the codec's closed vocabulary AND satisfies
    # every clean-state relation (both dispositions are value-bearing and
    # legal under selected): ONLY the independent derived_state_hash
    # recompute can betray the edit.
    payload = _materialization_seam_payload()
    assert payload["materialization_integrity"]["value_disposition"] == "substituted"
    payload["materialization_integrity"]["value_disposition"] = "equal_no_substitution"
    with pytest.raises(BundleSelfCheckError, match="derived_state_hash"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_forged_blocking_label() -> None:
    # A wire blocking label disagreeing with the cause population is
    # refused by the shared codec itself (the label is never trusted).
    payload = _materialization_seam_payload()
    payload["materialization_integrity"]["blocking_status"] = "blocking"
    with pytest.raises(BundleSelfCheckError, match="codec"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_blocking_account_under_selected_status() -> None:
    # A coherent-looking FORGED blocking projection (label, cause, and
    # withheld disposition all mutually consistent) is still refused under
    # any status other than materialization_unverified (seam §7.5).
    payload = _materialization_seam_payload()
    assert payload["provision_status"] == "selected"
    blocking_payload = _materialization_seam_payload(blocking=True)
    payload["materialization_integrity"] = blocking_payload["materialization_integrity"]
    with pytest.raises(BundleSelfCheckError, match="codec"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_tampered_blocking_cause() -> None:
    # An INVENTED rule id is refused by the codec's closed rule-id relation
    # (the TimelineIssueKind vocabulary), before any hash recompute.
    payload = _materialization_seam_payload(blocking=True)
    causes = payload["materialization_integrity"]["blocking_causes"]
    assert causes
    causes[0]["rule_id"] = "forged.softened_rule"
    with pytest.raises(BundleSelfCheckError, match="registered blocking timeline rule id"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_codec_coherent_cause_swap() -> None:
    # A REGISTERED-but-different rule id keeps the cause codec-coherent, so
    # ONLY the independent derived_state_hash recompute can betray the edit.
    payload = _materialization_seam_payload(blocking=True)
    causes = payload["materialization_integrity"]["blocking_causes"]
    assert causes
    assert causes[0]["rule_id"] != "timeline.ambiguous_suffix"
    causes[0]["rule_id"] = "timeline.ambiguous_suffix"
    with pytest.raises(BundleSelfCheckError, match="derived_state_hash"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_stale_recorded_hash() -> None:
    payload = _materialization_seam_payload()
    stale = seam_payload_derived_state_hash(
        dict(payload, provision_status="absent")
    )
    assert stale != payload["hashes"]["derived_state_hash"]
    payload["hashes"]["derived_state_hash"] = stale
    with pytest.raises(BundleSelfCheckError, match="derived_state_hash"):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_malformed_query_shape_as_typed_error() -> None:
    # A malformed row whose `query` member is not an object must surface as
    # the promised typed BundleSelfCheckError — never escape as a raw
    # AttributeError from the row-id derivation (the naming read is total).
    payload = _materialization_seam_payload()
    payload["query"] = []
    with pytest.raises(BundleSelfCheckError):
        check_seam_row_state_payload(payload)


def test_seam_row_codec_refuses_non_object_row_as_typed_error() -> None:
    # Same guarantee one level up: a row that is not an object at all is a
    # typed refusal of the row, not a raw shape error.
    with pytest.raises(BundleSelfCheckError):
        check_seam_row_state_payload([])  # ty: ignore[invalid-argument-type]
    with pytest.raises(BundleSelfCheckError):
        check_seam_row_state_payload({"query": {"provision": "section:1"}})


def test_seam_row_codec_checks_rows_without_materialization_too() -> None:
    # A read that never attempts a materialization carries no projection;
    # the row still passes the codec and its hash still recomputes.
    timelines, base = _materialization_read_fixture()
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:7/subsection:2",
        as_of="2016-01-01",
        base=base,
    )
    assert "materialization_integrity" not in payload
    check_seam_row_state_payload(payload)
    assert (
        seam_payload_derived_state_hash(payload)
        == payload["hashes"]["derived_state_hash"]
    )


def _status_fixture_version(
    text: str,
    *,
    effective: str = "2020-01-01",
    applicability: tuple[ScopePredicate, ...] = (),
) -> ProvisionVersion:
    content = IRNode(kind=IRNodeKind.SECTION, label="7", text=text)
    return ProvisionVersion(
        effective=effective,
        enacted="2019-12-01",
        content=content,
        applicability=applicability,
        source=OperationSource(
            statute_id="2019/1",
            enacted="2019-12-01",
            effective=effective,
            raw_text=text,
        ),
        content_hash=irnode_content_hash(content),
    )


@pytest.fixture
def honest_status_payloads(monkeypatch: pytest.MonkeyPatch) -> dict[str, JsonObj]:
    """Producer-emitted witnesses for every status in seam §2.1."""
    monkeypatch.setenv("LAWVM_ENABLE_FIXED_TERM_STATUTE_BOUNDS", "1")
    address = LegalAddress(path=(("section", "7"),))
    live_version = _status_fixture_version("7 § A live provision.")
    live_timelines = {
        address: ProvisionTimeline(address=address, versions=[live_version])
    }

    def state(
        *,
        timelines: dict[LegalAddress, ProvisionTimeline] = live_timelines,
        provision: str = "section:7",
        as_of: str = "2021-01-01",
        timeline_breaks: tuple[TimelineBreak, ...] = (),
        query_type: str = "governing",
    ) -> JsonObj:
        return build_provision_state_response(
            timelines=timelines,
            statute_id="2000/1",
            jurisdiction="fi",
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            timeline_breaks=timeline_breaks,
        )

    future_version = _status_fixture_version(
        "7 § A future provision.", effective="2030-01-01"
    )
    absent_timelines = {
        address: ProvisionTimeline(address=address, versions=[future_version])
    }
    scoped_version = _status_fixture_version(
        "7 § A scoped provision.",
        applicability=(ScopePredicate("territory", frozenset({"FI"})),),
    )
    scoped_timelines = {
        address: ProvisionTimeline(address=address, versions=[scoped_version])
    }
    equal_rank_timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=[
                _status_fixture_version("7 § Equal-rank candidate A."),
                _status_fixture_version("7 § Equal-rank candidate B."),
            ],
        )
    }
    ambiguous_timelines: dict[LegalAddress, ProvisionTimeline] = {}
    for chapter in ("1", "2"):
        candidate = LegalAddress(
            path=(("chapter", chapter), ("section", "7"))
        )
        ambiguous_timelines[candidate] = ProvisionTimeline(
            address=candidate,
            versions=[live_version],
        )
    timeline_break = TimelineBreak(
        amendment_id="2020/500",
        diagnostic_code="APPLY.OCCUPANCY_POLICY_VIOLATION",
        scope="statute",
        target_unit_kind="section",
        effective="2020-06-01",
    )
    expired_text = (
        "7 § Tämä laki tulee voimaan 1 päivänä tammikuuta 2020 ja on voimassa "
        "31 päivään joulukuuta 2020."
    )
    expired_version = _status_fixture_version(expired_text)
    expired_timelines = {
        address: ProvisionTimeline(address=address, versions=[expired_version])
    }
    unverified_text = (
        "7 § Voimaantulo Tämä laki tulee voimaan heti ja on voimassa vuoden "
        "voimaantulosta."
    )
    unverified_version = _status_fixture_version(unverified_text)
    unverified_timelines = {
        address: ProvisionTimeline(address=address, versions=[unverified_version])
    }

    payloads = {
        "selected": _materialization_seam_payload(),
        "absent": state(timelines=absent_timelines),
        "ambiguous_missing_scope": state(timelines=scoped_timelines),
        "ambiguous_equal_rank": state(timelines=equal_rank_timelines),
        "address_not_found": state(provision="section:404"),
        "ambiguous_address": state(
            timelines=ambiguous_timelines,
            provision="section:7",
        ),
        "invalid_address": state(provision="section:7/not-a-segment"),
        "invalid_query": state(as_of="2021-02-30"),
        "unsupported_jurisdiction": unsupported_jurisdiction_payload(
            jurisdiction="xx",
            statute_id="2000/1",
            provision="section:7",
            as_of="2021-01-01",
            query_type="governing",
        ),
        "expired": state(
            timelines=expired_timelines,
            as_of="2021-01-01",
            query_type="in_force",
        ),
        "expiry_unverified": state(
            timelines=unverified_timelines,
            as_of="2021-01-01",
            query_type="in_force",
        ),
        "timeline_unverified": state(timeline_breaks=(timeline_break,)),
        "materialization_unverified": _materialization_seam_payload(
            blocking=True
        ),
    }
    assert {payload["provision_status"] for payload in payloads.values()} == set(
        payloads
    )
    return payloads


@pytest.mark.parametrize(
    "status",
    (
        "selected",
        "absent",
        "ambiguous_missing_scope",
        "ambiguous_equal_rank",
        "address_not_found",
        "ambiguous_address",
        "invalid_address",
        "invalid_query",
        "unsupported_jurisdiction",
        "expired",
        "expiry_unverified",
        "timeline_unverified",
        "materialization_unverified",
    ),
)
def test_status_relation_accepts_each_honest_producer_shape(
    honest_status_payloads: dict[str, JsonObj], status: str
) -> None:
    check_state_payload_status_relations(honest_status_payloads[status])


def test_draft_04_accepts_an_occupancy_finding_with_its_historical_chapter() -> None:
    address = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    diagnostic = "APPLY.OCCUPANCY_POLICY_VIOLATION"
    refusal = TimelineBreak(
        amendment_id="2020/900", diagnostic_code=diagnostic, scope="address",
        target_unit_kind="section", target_section="7", target_chapter="2",
        effective="2020-06-01", reason="absent",
    )
    payload = build_provision_state_response(
        timelines={address: ProvisionTimeline(address=address, versions=[_status_fixture_version("7 §")])},
        statute_id="2000/1", jurisdiction="fi", provision="chapter:2/section:7",
        as_of="2020-07-01", timeline_breaks=(refusal,),
    )
    payload["spec_version"] = "0.4"
    payload["timeline_integrity"]["broken_at"] = refusal.to_wire()
    payload["timeline_integrity"]["breaks"] = [refusal.to_wire()]
    finding: JsonObj = {
        "diagnostic_code": diagnostic, "source_refs": ["fi.finlex.alkup.2020.900"],
        "detail": {"target_label": "7", "current_occupancy": "absent", "ctx_label": "REPEAL 2 luku 7 §"},
    }
    check_state_payload_status_relations(payload)
    assert _projection_status_matches_bundle_ledger(payload, finding_rows=[finding], residual_rows=[])
    finding["detail"]["ctx_label"] = "REPEAL 3 luku 7 §"
    assert not _projection_status_matches_bundle_ledger(payload, finding_rows=[finding], residual_rows=[])


@pytest.mark.parametrize("structured_target", (False, True))
def test_timeline_projection_bundle_ledger_match_requires_exact_window_identity(
    structured_target: bool,
) -> None:
    address = LegalAddress(path=(("chapter", "2"), ("section", "7")))
    timeline_break = TimelineBreak(
        amendment_id="2020/900",
        diagnostic_code="TEMPORAL.WINDOW_UNMATERIALIZED",
        scope="window",
        target_unit_kind="section",
        target_section="7",
        target_chapter="2",
        effective="2020-06-01",
        reason="temporally_bounded_overlay_insert",
        window_start="2020-06-01",
        window_end="2021-01-01",
        occupant_source_statute="2020/901",
        occupant_effective="2021-01-01",
        rule_id="temporally_bounded_overlay_insert",
    )
    payload = build_provision_state_response(
        timelines={
            address: ProvisionTimeline(
                address=address,
                versions=[_status_fixture_version("7 § Window owner witness.")],
            )
        },
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:2/section:7",
        as_of="2020-07-01",
        timeline_breaks=(timeline_break,),
    )
    payload["spec_version"] = "0.4"
    payload["timeline_integrity"]["broken_at"] = timeline_break.to_wire()
    payload["timeline_integrity"]["breaks"] = [timeline_break.to_wire()]
    detail: JsonObj = {
        "target_label": "7",
        "target_chapter": "2",
        "incoming_source_statute": "2020/900",
        "incoming_effective": "2020-06-01",
        "incoming_expires": "2021-01-01",
        "occupant_source_statute": "2020/901",
        "occupant_effective": "2021-01-01",
        "rule_id": "temporally_bounded_overlay_insert",
    }
    owner_finding: JsonObj = {
        "diagnostic_code": "APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT",
        "source_refs": ["fi.finlex.alkup.2020.900"],
        "detail": detail,
    }
    detail: JsonObj = owner_finding["detail"]
    if structured_target:
        del detail["target_label"]
        del detail["target_chapter"]
        detail["target_address"] = legal_address_wire(address)

    check_state_payload_status_relations(payload)
    # This is an inclusion-consistency relation only. A true result is never
    # consumed as BOOT-01 C-2 evidence.
    assert _projection_status_matches_bundle_ledger(
        payload,
        finding_rows=[owner_finding],
        residual_rows=[],
    )
    if structured_target:
        detail["target_address"] = legal_address_wire(
            LegalAddress(path=(("chapter", "9"), ("section", "7")))
        )
    else:
        detail["target_chapter"] = "9"
    assert not _projection_status_matches_bundle_ledger(
        payload,
        finding_rows=[owner_finding],
        residual_rows=[],
    )


# ---------------------------------------------------------------------------
# Real-corpus bundle (482/2024 — fixed-term with extension)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundle_482(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    root = tmp_path_factory.mktemp("certbundle")
    out = root / "482_2024"
    build_certificate_bundle(
        "482/2024",
        out,
        granularity="section",
        graph_store_root=root / "provenance_graph",
    )
    return out


@pytest.fixture(scope="module")
def draft_bundle_482(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    root = tmp_path_factory.mktemp("certbundle_draft")
    out = root / "482_2024"
    build_certificate_bundle(
        "482/2024",
        out,
        granularity="section",
        graph_store_root=root / "provenance_graph",
        provision_state_spec_version="0.5",
    )
    return out


def _envelope(bundle_dir: Path) -> JsonObj:
    return json.loads((bundle_dir / "certificate.json").read_text(encoding="utf-8"))


@_corpus_skip
def test_independent_checker_rejects_row_authored_profile_effect(
    bundle_482: Path, tmp_path: Path
) -> None:
    blocked = _blocked_bundle(bundle_482, tmp_path / "blocked_witness")
    residual_path = blocked / "residue/residuals.jsonl"
    rows = [
        json.loads(line)
        for line in residual_path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    target = next(
        row for row in rows if row["profile_effect"].get(PROFILE_ID) == "blocks"
    )
    target["profile_effect"][PROFILE_ID] = "permits"
    residual_path.write_text(
        "\n".join(canonical_json_bytes(row).decode("ascii") for row in rows) + "\n",
        encoding="utf-8",
    )

    result = check_certificate_bundle(blocked)

    assert result.status is CertificateEnvelopeCheckStatus.INVALID
    assert result.has_code(CertificateEnvelopeViolationCode.PROFILE_DISPOSITION_MISMATCH)


def _append_blocking_residual(bundle_dir: Path) -> None:
    """Append one explicit test-only C-2 residual and rebind dependent roots."""
    residual_path = bundle_dir / "residue/residuals.jsonl"
    rows = [
        json.loads(line)
        for line in residual_path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    witness: JsonObj = {
        "blocking": True,
        "diagnostic_code": "TEMPORAL.FIXED_TERM_EXPIRY_UNPARSEABLE",
        "finding_refs": [],
        "kind": "expiry_unverified",
        "profile_effect": {PROFILE_ID: "blocks"},
        "residual_id": "",
        "role": "obligation",
        "rule_id": "test.synthetic_blocking_witness",
        "scope": {"address": None, "date_range": [None, None]},
        "source_refs": [],
        "source_text": "synthetic blocking witness",
    }
    witness["residual_id"] = leaf_hash(D_RESIDUAL_LEDGER + ".id", witness)
    rows.append(witness)
    residual_path.write_text(
        "\n".join(canonical_json_bytes(row).decode("ascii") for row in rows) + "\n",
        encoding="utf-8",
    )

    envelope = _envelope(bundle_dir)
    residual_root = set_root(
        D_RESIDUAL_LEDGER,
        [leaf_hash(D_RESIDUAL_LEDGER, row) for row in rows],
    )
    envelope["artifacts"]["residual_ledger"]["root"] = residual_root
    envelope["roots"]["residual_root"] = residual_root
    by_kind: dict[str, int] = {}
    blocking_count = qualified_count = observation_count = frontier_count = 0
    for row in rows:
        kind = row["kind"]
        by_kind[kind] = by_kind.get(kind, 0) + 1
        effect = row["profile_effect"][PROFILE_ID]
        if effect == "blocks":
            blocking_count += 1
        elif effect == "qualifies":
            qualified_count += 1
        else:
            observation_count += 1
        if kind == "manual_frontier":
            frontier_count += 1
    envelope["residual_summary"] = {
        "blocking_count": blocking_count,
        "qualified_count": qualified_count,
        "observation_count": observation_count,
        "frontier_count": frontier_count,
        "by_kind": dict(sorted(by_kind.items())),
    }
    envelope["certificate_status"] = "blocked"
    envelope.pop("certificate_id", None)
    certificate_id = leaf_hash(D_CERT_ROOT, envelope)
    envelope["certificate_id"] = certificate_id
    (bundle_dir / "certificate.json").write_text(
        json.dumps(envelope, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    seam_path = bundle_dir / "projections/seam_rows.jsonl"
    wrappers = [
        json.loads(line) for line in seam_path.read_text(encoding="utf-8").splitlines() if line
    ]
    for wrapper in wrappers:
        wrapper["certificate"]["certificate_id"] = certificate_id
        wrapper["certificate"]["certificate_root"] = certificate_id
    seam_path.write_text(
        "\n".join(canonical_json_bytes(row).decode("ascii") for row in wrappers) + "\n",
        encoding="utf-8",
    )


def _blocked_bundle(bundle_482: Path, destination: Path) -> Path:
    """Make a self-consistent blocked witness from the currently qualified 482.

    The real 482/2024 producer emits no blocking residual. The BOOT-01 forge
    tests still need a genuine C-2 witness, so they use this explicit test-only
    residual and rebind every dependent root. It exercises the verifier's
    policy derivation without pretending the bundle-local row matches prove a
    blocker.
    """

    shutil.copytree(bundle_482, destination)
    _append_blocking_residual(destination)
    verify_bundle(destination)
    return destination


@_corpus_skip
def test_bundle_layout_complete(bundle_482: Path) -> None:
    for rel in (
        "certificate.json",
        "sources/source_artifacts.json",
        "policy/strict_profile.json",
        "policy/interpretation_policy.json",
        "policy/projection_specs.json",
        "policy/diagnostic_registry.json",
        "policy/checker_contract.json",
        "trace/certified_tree_transitions.jsonl",
        "trace/certified_tree_transitions.root",
        "materialization/base_tree.json",
        "materialization/content_blobs.jsonl",
        "materialization/state_roots.jsonl",
        "projections/seam_rows.jsonl",
        "residue/residuals.jsonl",
        "residue/findings.jsonl",
        "coverage/source_unit_coverage.jsonl",
        "coverage/potential_operation_coverage.jsonl",
    ):
        assert (bundle_482 / rel).is_file(), rel
    # Every declared source locator resolves to bundled bytes (§11.3).
    identities = json.loads(
        (bundle_482 / "sources/source_artifacts.json").read_text(encoding="utf-8")
    )
    assert identities, "no bundled sources"
    for identity in identities:
        assert (bundle_482 / identity["locator"]).is_file()


@_corpus_skip
def test_every_envelope_root_recomputes_from_bundle_contents(bundle_482: Path) -> None:
    recomputed = verify_bundle(bundle_482)
    envelope = _envelope(bundle_482)
    for name, value in envelope["roots"].items():
        assert recomputed[name] == value, name


@_corpus_skip
def test_independent_l3_trace_checker_matches_writer_roots(bundle_482: Path) -> None:
    """The real certificate producer is consumed by the independent L3 fold.

    ``verify_bundle`` is intentionally only the writer's self-check.  This
    guard drives the independent test-model checker from the fixture-only
    bank through a real 482/2024 bundle, proving that transition/checkpoint/blob
    roots and source-anchor residuals are independently reproducible without
    importing replay code.
    """

    def rows(relative: str) -> tuple[dict[str, Any], ...]:
        result: list[dict[str, Any]] = []
        for line in (bundle_482 / relative).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            decoded = json.loads(line)
            result.append(decoded.get("object", decoded))
        return tuple(result)

    envelope = _envelope(bundle_482)
    checkpoints = rows("materialization/state_roots.jsonl")
    identities = json.loads(
        (bundle_482 / "sources/source_artifacts.json").read_text(encoding="utf-8")
    )
    source_bytes = {
        identity["source_artifact_id"]: (bundle_482 / identity["locator"]).read_bytes()
        for identity in identities
    }
    residual_rows = rows("residue/residuals.jsonl")
    anchor_residuals = frozenset(
        (row["transition_id"], ref)
        for row in residual_rows
        if row.get("kind") == "source_anchor_unavailable"
        for ref in row.get("source_refs", [])
    )
    trace_root = (bundle_482 / "trace/certified_tree_transitions.root").read_text(
        encoding="utf-8"
    ).strip()
    source_coverage_rows = rows("coverage/source_unit_coverage.jsonl")
    potential_coverage_rows = rows("coverage/potential_operation_coverage.jsonl")
    result = check_certified_trace(
        TraceCheckInput(
            transition_rows=rows("trace/certified_tree_transitions.jsonl"),
            checkpoint_rows=checkpoints,
            content_blob_rows=rows("materialization/content_blobs.jsonl"),
            source_unit_coverage_rows=source_coverage_rows,
            potential_operation_coverage_rows=potential_coverage_rows,
            residual_rows=residual_rows,
            declared_change_dates=tuple(row["date"] for row in checkpoints),
            source_bytes=source_bytes,
            source_anchor_residuals=anchor_residuals,
            expected_transition_root=trace_root,
            expected_content_blobs_root=envelope["roots"]["content_blobs_root"],
            expected_materialization_root=envelope["roots"]["materialization_root"],
            expected_source_unit_coverage_root=envelope["artifacts"][
                "source_unit_coverage"
            ]["root"],
            expected_potential_operation_coverage_root=envelope["artifacts"][
                "potential_operation_coverage"
            ]["root"],
            expected_coverage_root=envelope["roots"]["coverage_root"],
        )
    )

    assert result.status is TraceCheckStatus.VALID, [
        item.to_canonical_dict() for item in result.violations
    ]
    assert result.transition_root == trace_root
    assert result.content_blobs_root == envelope["roots"]["content_blobs_root"]
    assert result.materialization_root == envelope["roots"]["materialization_root"]
    assert result.source_unit_coverage_root == envelope["artifacts"][
        "source_unit_coverage"
    ]["root"]
    assert result.potential_operation_coverage_root == envelope["artifacts"][
        "potential_operation_coverage"
    ]["root"]
    assert result.coverage_root == envelope["roots"]["coverage_root"]


@_corpus_skip
def test_independent_certificate_envelope_checker_accepts_real_bundle(
    bundle_482: Path,
) -> None:
    result = check_certificate_bundle(bundle_482)

    assert result.status is CertificateEnvelopeCheckStatus.VALID, [
        item.to_canonical_dict() for item in result.violations
    ]
    assert result.trace_result is not None
    assert result.trace_result.status is TraceCheckStatus.VALID
    assert result.recomputed_roots["projection_root"]
    assert result.recomputed_roots["coverage_root"]


@_corpus_skip
def test_independent_certificate_envelope_checker_rejects_tampered_source(
    bundle_482: Path,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "tampered_certificate"
    shutil.copytree(bundle_482, destination)
    source_path = next((destination / "sources").glob("*.bin"))
    source_path.write_bytes(source_path.read_bytes() + b"tampered")

    result = check_certificate_bundle(destination)

    assert result.status is CertificateEnvelopeCheckStatus.INVALID
    assert result.has_code(CertificateEnvelopeViolationCode.SOURCE_HASH_MISMATCH)


@_corpus_skip
def test_independent_certificate_envelope_checker_checks_trace_sidecar(
    bundle_482: Path,
    tmp_path: Path,
) -> None:
    destination = tmp_path / "tampered_trace_sidecar"
    shutil.copytree(bundle_482, destination)
    (destination / "trace/certified_tree_transitions.root").write_text(
        "sha256:" + "0" * 64,
        encoding="utf-8",
    )

    result = check_certificate_bundle(destination)

    assert result.status is CertificateEnvelopeCheckStatus.INVALID
    assert result.has_code(CertificateEnvelopeViolationCode.ROOT_MISMATCH)


@_corpus_skip
def test_certificate_root_and_id_recompute(bundle_482: Path) -> None:
    envelope = _envelope(bundle_482)
    envelope_without_id = {k: v for k, v in envelope.items() if k != "certificate_id"}
    root = leaf_hash("lawvm.certificate.v0.root", envelope_without_id)
    assert envelope["certificate_id"] == root
    assert envelope["certificate_id"].startswith("sha256:")


@_corpus_skip
def test_projection_universe_reconciles(bundle_482: Path) -> None:
    envelope = _envelope(bundle_482)
    # Independent recompute: fold the trace per change date, count
    # (active address, interval) pairs per §5.5 all_address_interval_states.
    checkpoints = [
        json.loads(line)
        for line in (bundle_482 / "materialization/state_roots.jsonl").read_text().splitlines()
        if line.strip()
    ]
    transitions = [
        json.loads(line)
        for line in (bundle_482 / "trace/certified_tree_transitions.jsonl").read_text().splitlines()
        if line.strip()
    ]
    state: set[str] = set()
    universe = 0
    by_date: dict[str, list[JsonObj]] = {}
    for row in transitions:
        by_date.setdefault(row["effective_date"], []).append(row)
    for checkpoint in checkpoints:
        for row in by_date.get(checkpoint["date"], []):
            if row["action"] == "set_subtree":
                state.add(row["target_address"])
            else:
                state.discard(row["target_address"])
        universe += len(state)
    coverage = envelope["projection_coverage"]["seam"]
    assert coverage["row_count"] + coverage["omitted_row_count"] == universe
    wrappers = [
        json.loads(line)
        for line in (bundle_482 / "projections/seam_rows.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(wrappers) == coverage["row_count"]


@_corpus_skip
def test_projection_universe_carries_complete_ordered_intervals(
    bundle_482: Path,
) -> None:
    envelope = _envelope(bundle_482)
    checkpoints = [
        json.loads(line)
        for line in (bundle_482 / "materialization/state_roots.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    boundaries = [row["date"] for row in checkpoints]
    expected_end_by_start = {
        start: (
            boundaries[index + 1]
            if index + 1 < len(boundaries)
            else envelope["time_scope"]["to"]
        )
        for index, start in enumerate(boundaries)
    }
    wrappers = _seam_wrappers(bundle_482)
    assert wrappers
    for wrapper in wrappers:
        start, end = wrapper["universe"]["interval"]
        assert date.fromisoformat(start).isoformat() == start
        assert date.fromisoformat(end).isoformat() == end
        assert end == expected_end_by_start[start]


@_corpus_skip
def test_seam_rows_carry_parentage_and_payload_only_hash(bundle_482: Path) -> None:
    envelope = _envelope(bundle_482)
    wrappers = [
        json.loads(line)
        for line in (bundle_482 / "projections/seam_rows.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    specs = json.loads((bundle_482 / "policy/projection_specs.json").read_text(encoding="utf-8"))
    excluded = specs["projections"]["seam"]["hash_excluded_members"]
    assert excluded == ["engine"]
    for wrapper in wrappers:
        parentage = wrapper["certificate"]
        assert parentage["certificate_id"] == envelope["certificate_id"]
        assert parentage["projection_schema"] == "lawvm.provision_state.v1"
        # One canonical owner: the certified projection must carry exactly the
        # seam contract version the seam itself serves.
        from lawvm.provision_state_response import SPEC_VERSION as seam_spec_version

        assert parentage["projection_spec_version"] == seam_spec_version
        # §3.4: only the payload's hash view is hashed; parentage and the
        # run-provenance engine block never feed the hash.
        assert parentage["projection_hash"] == projection_payload_hash(
            wrapper["projection_payload"], excluded
        )
        assert "certificate" not in wrapper["projection_payload"]
        # The engine block stays VISIBLE on the emitted payload (§3.4).
        assert "engine" in wrapper["projection_payload"]
        assert wrapper["certification_status"] in (
            "confirmed",
            "qualified",
            "blocked",
            "not_applicable",
        )


@_corpus_skip
def test_482_certificate_status_computed_and_qualified(bundle_482: Path) -> None:
    """482/2024's current source-anchor obligations qualify, not block.

    The clean/qualified arms of the algebra are covered synthetically above;
    this pins that the emitted status is COMPUTED from the rows, not chosen.
    """
    envelope = _envelope(bundle_482)
    residuals = [
        json.loads(line)
        for line in (bundle_482 / "residue/residuals.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    blocking = [r for r in residuals if r["profile_effect"].get(PROFILE_ID) == "blocks"]
    assert not blocking
    assert envelope["certificate_status"] == "qualified"
    assert envelope["residual_summary"]["blocking_count"] == len(blocking)
    # Fixed-term machinery exercised: the work-level expires_on dates are
    # committed boundary dates (§2.1). Until the §7.2 family verifier exists,
    # post-expiry rows are qualified for inclusion/codec coherence only and do
    # not confirm negative-state truth.
    wrappers = [
        json.loads(line)
        for line in (bundle_482 / "projections/seam_rows.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    expired_rows = [w for w in wrappers if w["projection_payload"]["provision_status"] == "expired"]
    assert expired_rows
    assert all(w["certification_status"] == "qualified" for w in expired_rows)
    assert all(w["projection_payload"]["version"] is None for w in expired_rows)


@_corpus_skip
def test_blocking_findings_have_residual_rows(bundle_482: Path) -> None:
    findings = [
        json.loads(line)
        for line in (bundle_482 / "residue/findings.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    residuals = [
        json.loads(line)
        for line in (bundle_482 / "residue/residuals.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    refs = {ref for r in residuals for ref in r["finding_refs"]}
    for finding in findings:
        if finding["blocking"]:
            assert finding["finding_id"] in refs, finding["diagnostic_code"]


@_corpus_skip
def test_tampered_bundle_fails_self_check(bundle_482: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "tampered"
    shutil.copytree(bundle_482, tampered)
    blobs_path = tampered / "materialization/content_blobs.jsonl"
    rows = blobs_path.read_text(encoding="utf-8").splitlines()
    row = json.loads(rows[0])
    row["content_json"]["text"] = (row["content_json"].get("text") or "") + " TAMPERED"
    rows[0] = canonical_json_bytes(row).decode("ascii")
    blobs_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    with pytest.raises(BundleSelfCheckError):
        verify_bundle(tampered)


@_corpus_skip
def test_tampered_envelope_root_fails_self_check(bundle_482: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "tampered_envelope"
    shutil.copytree(bundle_482, tampered)
    cert_path = tampered / "certificate.json"
    envelope = json.loads(cert_path.read_text(encoding="utf-8"))
    envelope["roots"]["residual_root"] = "sha256:" + "0" * 64
    cert_path.write_text(json.dumps(envelope, ensure_ascii=True, sort_keys=True, indent=1))
    with pytest.raises(BundleSelfCheckError):
        verify_bundle(tampered)


@_corpus_skip
@pytest.mark.slow
def test_two_runs_byte_identical(bundle_482: Path, tmp_path: Path) -> None:
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    second = tmp_path / "second"
    build_certificate_bundle(
        "482/2024",
        second,
        granularity="section",
        graph_store_root=tmp_path / "graph",
    )
    first_files = sorted(p.relative_to(bundle_482) for p in bundle_482.rglob("*") if p.is_file())
    second_files = sorted(p.relative_to(second) for p in second.rglob("*") if p.is_file())
    assert first_files == second_files
    mismatched = [
        str(rel)
        for rel in first_files
        if not filecmp.cmp(bundle_482 / rel, second / rel, shallow=False)
    ]
    assert mismatched == []


# ---------------------------------------------------------------------------
# Build-consumption registration (taint-checkable build liveness slice)
# ---------------------------------------------------------------------------


@_corpus_skip
def test_bundle_emission_registers_taint_checkable_build(bundle_482: Path) -> None:
    """Emission writes a BuildRecord keyed by the certificate root.

    The writer consumes no manual-claim assertions today, so the record must
    still exist with consumption_instrumented=True and count=0 — that is what
    distinguishes a clean build from an uninstrumented one.
    """
    from lawvm.core.build_consumption import (
        BuildConsumptionStatus,
        BuildRef,
        query_retraction_taint_for_build_refs,
    )
    from lawvm.core.provenance_graph import ArtifactRef
    from lawvm.core.provenance_graph_storage import GraphStore

    envelope = _envelope(bundle_482)
    certificate_root = envelope["certificate_id"]
    expected_build_id = f"cert:lawvm.certificate.v0.4.1:{certificate_root}"

    store = GraphStore(bundle_482.parent / "provenance_graph")
    index = store.load_build_record_index()
    assert expected_build_id in index
    record = index[expected_build_id]
    assert record.consumption_instrumented is True
    assert record.consumed_subject_count == 0
    assert record.artifact_ref.content_hash == certificate_root

    # The persisted graph snapshot carries the build node; the four-state
    # query reports the build CLEAN (known + instrumented + zero consumption).
    snapshots = sorted((store._root / "snapshots").glob("*.json"))
    assert snapshots
    graph = store.read_graph(snapshots[-1].stem)
    build_ref = BuildRef.mint(
        build_kind="cert",
        schema="lawvm.certificate.v0.4.1",
        content_hash=certificate_root,
        artifact_ref=ArtifactRef(
            artifact_type="certificate_bundle",
            artifact_id=certificate_root,
            content_hash=certificate_root,
        ),
    )
    (finding,) = query_retraction_taint_for_build_refs(graph, (build_ref,), {}, index)
    assert finding.taint_status == BuildConsumptionStatus.CLEAN

    # Cert-root cycle guard: the consumption record is an emission sidecar,
    # never inside the bundle (else certificate_root <-> graph cycle).
    assert not list(bundle_482.rglob("*consumed_by_build*"))


# ---------------------------------------------------------------------------
# Receipt consistency cross-check (diff-vs-receipt divergence detector)
# ---------------------------------------------------------------------------


def _receipt(op_id: str, *body_relative_addrs: str) -> WriteReceipt:
    """A WriteReceipt whose declared footprint touches the given covering units.

    Footprint TreePaths begin at the addressable body root (rendered
    ``hcontainer:/`` under the receipt address grammar), matching real replay
    receipts; the remaining segments are the body-relative covering address the
    cross-check compares against certificate transition target addresses.
    """
    def _seg(token: str) -> tuple[str, str]:
        kind, _, label = token.partition(":")
        return (kind, label)

    replaced: tuple[tuple[tuple[str, str], ...], ...] = tuple(
        (("hcontainer", ""), *(_seg(token) for token in addr.split("/")))
        for addr in body_relative_addrs
    )
    return WriteReceipt(
        op_id=op_id,
        helper="test",
        action="replace",
        bound_target_path=None,
        landed_primary_path=None,
        replaced_paths=replaced,
    )


def _transition(transition_id: str, target_address: str) -> dict[str, Any]:
    return {
        "transition_id": transition_id,
        "target_address": target_address,
        "effective_date": "2010-01-01",
    }


def test_receipt_divergence_code_is_a_non_blocking_observation() -> None:
    rows = build_diagnostic_registry_rows({})
    (row,) = [r for r in rows if r["code"] == RECEIPT_TRANSITION_DIVERGENCE_CODE]
    assert row["role"] == "observation"
    assert row["allowed_residual_kinds"] == []
    # observation -> profile permits -> never blocks or qualifies the certificate.
    assert row["profile_disposition"][PROFILE_ID] == "permits"


def test_cross_check_quiet_on_consistent_replay() -> None:
    # Transition target explained by an attributed op's receipt footprint.
    transitions = [_transition("t1", "chapter:1/section:4/subsection:3")]
    op_transitions = {"op_a": ["t1"]}
    receipts = [_receipt("op_a", "chapter:1/section:4/subsection:3")]

    divergences, notes = cross_check_transitions_against_receipts(
        transition_rows=transitions,
        op_transitions=op_transitions,
        write_receipts=receipts,
    )
    assert divergences == []
    assert notes and "0 diff-vs-receipt divergence" in notes[0]


def test_cross_check_explains_via_ancestor_and_descendant_footprints() -> None:
    # A whole-section receipt explains a subsection transition (ancestor leg);
    # a subsection receipt explains the section transition it tiles (descendant).
    transitions = [
        _transition("t_sub", "chapter:1/section:4/subsection:2"),
        _transition("t_sec", "chapter:2/section:9"),
    ]
    op_transitions = {"op_sec": ["t_sub"], "op_subleg": ["t_sec"]}
    receipts = [
        _receipt("op_sec", "chapter:1/section:4"),
        _receipt("op_subleg", "chapter:2/section:9/subsection:1"),
    ]
    divergences, _ = cross_check_transitions_against_receipts(
        transition_rows=transitions,
        op_transitions=op_transitions,
        write_receipts=receipts,
    )
    assert divergences == []


def test_cross_check_fires_on_diff_vs_receipt_divergence() -> None:
    # Transition attributes to an op whose receipt footprint touches an
    # unrelated address: genuine divergence, one NON-BLOCKING finding.
    transitions = [_transition("t1", "chapter:1/section:4/subsection:3")]
    op_transitions = {"op_a": ["t1"]}
    receipts = [_receipt("op_a", "chapter:7/section:99")]

    divergences, notes = cross_check_transitions_against_receipts(
        transition_rows=transitions,
        op_transitions=op_transitions,
        write_receipts=receipts,
    )
    assert len(divergences) == 1
    div = divergences[0]
    assert div["transition_id"] == "t1"
    assert div["target_address"] == "chapter:1/section:4/subsection:3"
    assert div["attributed_op_ids"] == ["op_a"]
    assert div["attributed_ops_with_receipts"] == 1
    assert "1 diff-vs-receipt divergence" in notes[0]


def test_cross_check_quiet_on_legitimate_zero_receipt_transition() -> None:
    # Temporary-act lapse restoration / enacted-base first materialization:
    # the covering-state transition has NO attributed op, so no receipt is
    # expected. It is accounted as zero-receipt, never flagged.
    transitions = [_transition("t_expiry", "chapter:5/section:50/subsection:1")]
    op_transitions: dict[str, list[str]] = {}  # no op attributes to t_expiry
    receipts: list[WriteReceipt] = []

    divergences, notes = cross_check_transitions_against_receipts(
        transition_rows=transitions,
        op_transitions=op_transitions,
        write_receipts=receipts,
    )
    assert divergences == []
    assert "1 legitimate zero-receipt" in notes[0]
    assert "0 diff-vs-receipt divergence" in notes[0]


_HASH_A = "a" * 64
_HASH_B = "b" * 64


def test_receipt_footprint_alignment_accepts_matching_covering_state() -> None:
    import dataclasses

    receipt = dataclasses.replace(
        _receipt("op_align", "section:7"),
        pre_hashes={"hcontainer:/section:7": _HASH_A},
        post_hashes={"hcontainer:/section:7": _HASH_B},
    )
    prev = {"section:7": _HASH_A}
    cur = {"section:7": _HASH_B}
    assert _receipt_footprint_hashes_align_with_covering_state(
        receipt, "section:7", prev, cur
    )


def test_receipt_footprint_alignment_rejects_hash_mismatch() -> None:
    import dataclasses

    receipt = dataclasses.replace(
        _receipt("op_mismatch", "section:7"),
        pre_hashes={"hcontainer:/section:7": _HASH_A},
        post_hashes={"hcontainer:/section:7": _HASH_B},
    )
    prev = {"section:7": _HASH_A}
    cur = {"section:7": "c" * 64}
    assert not _receipt_footprint_hashes_align_with_covering_state(
        receipt, "section:7", prev, cur
    )


# ---------------------------------------------------------------------------
# Footprint-only typed-transition writer qualification (external review §7)
# ---------------------------------------------------------------------------


def _source_anchor_unavailable_pairs(
    transition_rows: Sequence[Mapping[str, Any]],
    anchored_refs: set[tuple[str, str]],
) -> set[tuple[str, str]]:
    """Mirror trace spec §7 residual pairing for qualification tests."""
    pairs: set[tuple[str, str]] = set()
    for row in transition_rows:
        for ref in row.get("source_refs", ()):
            key = (row["transition_id"], ref)
            if key not in anchored_refs:
                pairs.add(key)
    return pairs


def _lo_op_with_source(
    op_id: str,
    statute_id: str,
    effective: str,
    *,
    enacted: str = "",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id=statute_id,
            effective=effective,
            enacted=enacted or effective,
        ),
    )


def test_footprint_typed_projection_does_not_upgrade_source_grounding() -> None:
    """Aligned footprint hashes may emit typed transitions without byte anchors.

    The projection must keep ``source_anchors`` empty and every source_ref must
    still require an explicit ``source_anchor_unavailable`` obligation — never
    stronger grounding or implied execution authority.
    """
    receipt = dataclasses.replace(
        _receipt("op_footprint", "section:7"),
        pre_hashes={"hcontainer:/section:7": _HASH_A},
        post_hashes={"hcontainer:/section:7": _HASH_B},
    )
    rows = certified_tree_transitions_from_receipt(
        receipt,
        effective_date="2025-06-01",
        source_refs=("fi.finlex.alkup.2025.368",),
        source_anchors=(),
    )
    assert rows
    assert all(row.source_anchors == () for row in rows)

    typed_row = {
        "transition_id": rows[0].transition_id,
        "effective_date": "2025-06-01",
        "target_address": "section:7",
        "source_refs": list(rows[0].source_refs),
        "source_anchors": [],
        "flags": {"typed_producer": True},
    }
    unavailable = _source_anchor_unavailable_pairs([typed_row], anchored_refs=set())
    assert unavailable == {
        (rows[0].transition_id, "fi.finlex.alkup.2025.368"),
    }
    anchor_residual: JsonObj = {
        "diagnostic_code": SOURCE_ANCHOR_UNAVAILABLE_CODE,
        "kind": "source_anchor_unavailable",
        "profile_effect": {PROFILE_ID: "qualifies"},
        "scope": {
            "address": "section:7",
            "date_range": ["2025-06-01", None],
        },
    }
    typed_core = rows[0].to_jsonable_dict()
    assert typed_core["source_anchors"] == []
    assert "effect_execution_authorization" not in typed_core
    assert residual_effect(anchor_residual, PROFILE_ID) == "qualifies"
    assert (
        build_disposition_matrix({})[SOURCE_ANCHOR_UNAVAILABLE_CODE][PROFILE_ID]
        == "qualifies"
    )
    assert (
        certification_status_for_row(
            "selected",
            row_address="section:7",
            row_interval=("2025-06-01", None),
            residual_rows=[anchor_residual],
        )
        == "qualified"
    )


def test_same_date_distinct_ops_keep_individual_transition_attribution() -> None:
    """Multiple writes on one boundary date keep per-op receipt accounting."""
    transitions = [
        {
            **_transition("t_sec1", "section:1"),
            "effective_date": "2020-06-01",
        },
        {
            **_transition("t_sec2", "section:2"),
            "effective_date": "2020-06-01",
        },
    ]
    op_transitions = {"op_alpha": ["t_sec1"], "op_beta": ["t_sec2"]}
    receipts = [
        _receipt("op_alpha", "section:1"),
        _receipt("op_beta", "section:2"),
    ]
    divergences, notes = cross_check_transitions_against_receipts(
        transition_rows=transitions,
        op_transitions=op_transitions,
        write_receipts=receipts,
    )
    assert divergences == []
    assert "0 diff-vs-receipt divergence" in notes[0]

    merge_candidates: list[dict[str, Any]] = [
        {
            "effective_date": "2020-06-01",
            "target_address": "section:1",
            "flags": {"typed_producer": True},
        },
        {
            "effective_date": "2020-06-01",
            "target_address": "section:2",
            "flags": {"typed_producer": True},
        },
    ]
    merged = sorted(
        merge_candidates,
        key=lambda r: (
            r["effective_date"],
            r["target_address"],
            0 if r.get("flags", {}).get("typed_producer") else 1,
        ),
    )
    assert [row["target_address"] for row in merged] == ["section:1", "section:2"]


def test_lo_op_trace_lookups_are_per_op_not_first_row_wins() -> None:
    """Ambiguous source joins must not collapse to whichever lo_op appeared first."""
    artifact_map = {"2025/368": "fi.finlex.alkup.2025.368"}
    op_late = _lo_op_with_source("op_late", "2025/368", "2025-12-01")
    op_early = _lo_op_with_source("op_early", "2025/368", "2025-06-01")
    forward = _lo_op_trace_lookups((op_late, op_early), artifact_map)
    reverse = _lo_op_trace_lookups((op_early, op_late), artifact_map)
    assert forward.eff_date_by_op_id == reverse.eff_date_by_op_id == {
        "op_late": "2025-12-01",
        "op_early": "2025-06-01",
    }
    assert forward.source_artifact_by_op_id == reverse.source_artifact_by_op_id == {
        "op_late": "fi.finlex.alkup.2025.368",
        "op_early": "fi.finlex.alkup.2025.368",
    }


def test_footprint_effective_date_uses_per_op_not_source_statute_first_seen() -> None:
    """Footprint-only emission must not substitute the source statute's first date."""
    artifact_map = {"2025/368": "fi.finlex.alkup.2025.368"}
    lookups = _lo_op_trace_lookups(
        (
            _lo_op_with_source("op_early", "2025/368", "2025-06-01"),
            _lo_op_with_source("op_future", "2025/368", "2026-03-01"),
        ),
        artifact_map,
    )
    assert lookups.eff_date_by_sid["2025/368"] == "2025-06-01"
    assert lookups.eff_date_by_op_id["op_future"] == "2026-03-01"
    footprint_date = lookups.eff_date_by_op_id.get("op_future")
    source_statute_date = lookups.eff_date_by_sid.get("2025/368")
    assert footprint_date == "2026-03-01"
    assert footprint_date != source_statute_date


# ---------------------------------------------------------------------------
# BOOT-01: policy-bindings + disposition-matrix content binding (Pro §2/§8)
# ---------------------------------------------------------------------------


def test_disposition_matrix_is_engine_derived_and_rooted() -> None:
    # The matrix derives blocks/qualifies/permits from FINDING_REGISTRY under
    # the pinned profile fields. Flipping a profile gate changes a cell -> root.
    gated = build_disposition_matrix({"allows_estimated_dates": True})
    ungated = build_disposition_matrix({"allows_estimated_dates": False})
    assert (
        gated["TIME.ESTIMATED_EFFECTIVE_DATE"][PROFILE_ID] == "qualifies"
        and ungated["TIME.ESTIMATED_EFFECTIVE_DATE"][PROFILE_ID] == "blocks"
    )
    assert disposition_matrix_root(gated) != disposition_matrix_root(ungated)


def test_registry_rows_derive_disposition_from_matrix() -> None:
    # BOOT-01 item B: a row's profile_disposition equals the engine matrix cell;
    # the row never authors its own disposition independently.
    fields = {"allows_estimated_dates": False}
    matrix = build_disposition_matrix(fields)
    rows = build_diagnostic_registry_rows(fields)
    for row in rows:
        assert row["profile_disposition"] == matrix[row["code"]]


def test_policy_bindings_binds_real_roots_and_marks_absent_honestly() -> None:
    # DUAL-01: the absent selection-profile is an explicit null, never a fake
    # hash; the bound roots are exactly the values passed.
    pb = build_policy_bindings(
        diagnostic_registry_root="sha256:" + "a" * 64,
        profile_manifest_root="sha256:" + "b" * 64,
        disposition_matrix_root="sha256:" + "c" * 64,
        source_policy_root="sha256:" + "d" * 64,
        selection_profile_root=None,
    )
    assert pb["selection_profile_root"] is None
    assert pb["diagnostic_registry_root"] == "sha256:" + "a" * 64
    assert pb["schema"] == D_POLICY_BINDINGS
    # the root is sensitive to a bound member changing.
    other = dict(pb, disposition_matrix_root="sha256:" + "0" * 64)
    assert policy_bindings_root(pb) != policy_bindings_root(other)


@_corpus_skip
def test_policy_bindings_committed_in_cert_root_set(bundle_482: Path) -> None:
    env = _envelope(bundle_482)
    assert env["certificate_root_profile"] == CERTIFICATE_ROOT_PROFILE
    assert "policy_bindings_root" in env["roots"]
    assert env["root_members"] == sorted(env["roots"])
    pb = json.loads((bundle_482 / "policy/policy_bindings.json").read_text(encoding="utf-8"))
    # bound to the ACTUAL committed manifest roots; absent input is honest null.
    assert pb["diagnostic_registry_root"] == env["artifacts"]["diagnostic_registry_manifest"]["root"]
    assert pb["profile_manifest_root"] == env["artifacts"]["profile_manifest"]["root"]
    assert pb["disposition_matrix_root"] == env["artifacts"]["disposition_matrix_manifest"]["root"]
    assert pb["source_policy_root"] == env["artifacts"]["interpretation_policy_manifest"]["root"]
    assert pb["selection_profile_root"] is None


def _reroot_after_policy_forge(bundle_dir: Path) -> None:
    """Faithfully recompute every policy/cert root after a registry/matrix edit.

    Mirrors a real attacker who rewrites a policy input AND recomputes all
    dependent roots so the bundle is INTERNALLY self-consistent. The only thing
    that must still betray the forge is the engine re-derivation in verify_bundle.
    """
    matrix_path = bundle_dir / "policy/disposition_matrix.json"
    registry_path = bundle_dir / "policy/diagnostic_registry.json"
    pb_path = bundle_dir / "policy/policy_bindings.json"
    cert_path = bundle_dir / "certificate.json"

    matrix_doc = json.loads(matrix_path.read_text(encoding="utf-8"))
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    pb = json.loads(pb_path.read_text(encoding="utf-8"))
    env = json.loads(cert_path.read_text(encoding="utf-8"))

    new_matrix_root = disposition_matrix_root(matrix_doc["matrix"])
    new_registry_root = leaf_hash("lawvm.diagnostic_registry.v0", registry)
    pb["disposition_matrix_root"] = new_matrix_root
    pb["diagnostic_registry_root"] = new_registry_root
    new_pb_root = policy_bindings_root(pb)

    env["artifacts"]["disposition_matrix_manifest"]["root"] = new_matrix_root
    env["artifacts"]["diagnostic_registry_manifest"]["root"] = new_registry_root
    env["artifacts"]["policy_bindings_manifest"]["root"] = new_pb_root
    env["roots"]["policy_bindings_root"] = new_pb_root

    matrix_path.write_text(json.dumps(matrix_doc, sort_keys=True), encoding="utf-8")
    registry_path.write_text(json.dumps(registry, sort_keys=True), encoding="utf-8")
    pb_path.write_text(json.dumps(pb, sort_keys=True), encoding="utf-8")

    env.pop("certificate_id", None)
    new_cert_root = leaf_hash("lawvm.certificate.v0.root", env)
    env["certificate_id"] = new_cert_root
    cert_path.write_text(json.dumps(env, sort_keys=True), encoding="utf-8")

    # A complete attacker also re-points the seam parentage at the new cert root,
    # so the bundle is FULLY internally consistent; the engine re-derivation is
    # then the SOLE remaining betrayal.
    seam_path = bundle_dir / "projections/seam_rows.jsonl"
    wrappers = [
        json.loads(line)
        for line in seam_path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    for wrapper in wrappers:
        wrapper["certificate"]["certificate_id"] = new_cert_root
        wrapper["certificate"]["certificate_root"] = new_cert_root
    seam_path.write_text(
        "\n".join(canonical_json_bytes(w).decode("ascii") for w in wrappers) + "\n",
        encoding="utf-8",
    )


@_corpus_skip
def test_forged_registry_disposition_caught(bundle_482: Path, tmp_path: Path) -> None:
    # THE load-bearing BOOT-01 drill: a residual kind blocks under the original
    # registry; rewrite registry+matrix so that kind PERMITS; recompute every
    # dependent root (so the bundle is internally consistent); verify_bundle MUST
    # still fail because the disposition is re-derived from the engine.
    blocked = _blocked_bundle(bundle_482, tmp_path / "blocked_witness")
    forged = tmp_path / "forged_registry"
    shutil.copytree(blocked, forged)

    env = _envelope(forged)
    residuals = [
        json.loads(line)
        for line in (forged / "residue/residuals.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    blocking_codes = sorted(
        {r["diagnostic_code"] for r in residuals if r["profile_effect"].get(PROFILE_ID) == "blocks"}
    )
    assert blocking_codes, "fixture must carry a blocking residual to forge"
    victim = blocking_codes[0]

    # Forge the matrix cell + registry row for the victim: blocks -> permits.
    matrix_path = forged / "policy/disposition_matrix.json"
    matrix_doc = json.loads(matrix_path.read_text(encoding="utf-8"))
    assert matrix_doc["matrix"][victim][PROFILE_ID] == "blocks"
    matrix_doc["matrix"][victim][PROFILE_ID] = "permits"
    matrix_path.write_text(json.dumps(matrix_doc, sort_keys=True), encoding="utf-8")

    registry_path = forged / "policy/diagnostic_registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    for row in registry["rows"]:
        if row["code"] == victim:
            row["profile_disposition"][PROFILE_ID] = "permits"
    registry_path.write_text(json.dumps(registry, sort_keys=True), encoding="utf-8")

    _reroot_after_policy_forge(forged)

    with pytest.raises(BundleSelfCheckError) as exc:
        verify_bundle(forged)
    assert "BOOT-01" in str(exc.value)


@_corpus_skip
def test_forged_registry_without_reroot_also_caught(bundle_482: Path, tmp_path: Path) -> None:
    # Even a lazy attacker who edits the matrix but does NOT recompute roots is
    # caught (the engine re-derivation disagrees before any root check).
    forged = tmp_path / "forged_lazy"
    shutil.copytree(bundle_482, forged)
    matrix_path = forged / "policy/disposition_matrix.json"
    matrix_doc = json.loads(matrix_path.read_text(encoding="utf-8"))
    victim = next(
        c for c, cells in matrix_doc["matrix"].items() if cells[PROFILE_ID] == "blocks"
    )
    matrix_doc["matrix"][victim][PROFILE_ID] = "permits"
    matrix_path.write_text(json.dumps(matrix_doc, sort_keys=True), encoding="utf-8")
    with pytest.raises(BundleSelfCheckError):
        verify_bundle(forged)


@_corpus_skip
def test_row_authored_blocking_forged_derives_from_registry(
    bundle_482: Path, tmp_path: Path
) -> None:
    # Flip a residual row's cached profile_effect blocks->permits WITHOUT touching
    # the engine policy. verify_bundle derives the disposition from the engine, so
    # the tampered row field is rejected (the verdict is registry/engine-derived,
    # not row-authored).
    blocked = _blocked_bundle(bundle_482, tmp_path / "blocked_witness")
    forged = tmp_path / "row_forged"
    shutil.copytree(blocked, forged)
    res_path = forged / "residue/residuals.jsonl"
    lines = [line for line in res_path.read_text(encoding="utf-8").splitlines() if line]
    rows = [json.loads(line) for line in lines]
    target = next(
        i for i, r in enumerate(rows) if r["profile_effect"].get(PROFILE_ID) == "blocks"
    )
    rows[target]["profile_effect"][PROFILE_ID] = "permits"
    res_path.write_text(
        "\n".join(canonical_json_bytes(r).decode("ascii") for r in rows) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(BundleSelfCheckError) as exc:
        verify_bundle(forged)
    assert "BOOT-01" in str(exc.value)


# ---------------------------------------------------------------------------
# Materialization- and temporal-witness bundle (real 482/2024 replay resolved
# through the LIVE provision-state runtime waist, plus locally constructed
# synthetic witnesses: a descendant subsection overlay so a bundle row's read
# ATTEMPTS the whole-statute PIT materialization, and an unresolved timeline
# break + scheduler delta so a bundle row serves the runtime's temporal
# refusal exactly as the live seam would)
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _SeamRuntimeWitness:
    """The grafted live runtime plus the addresses its witnesses target."""

    runtime: Any
    parent_address: LegalAddress  # composite parent (materialization witness)
    break_address: LegalAddress  # unresolved-break + scheduler-delta target
    breaks: tuple[TimelineBreak, ...]


@pytest.fixture(scope="module")
def runtime_482() -> Any:
    """One shared LIVE provision-state runtime compile for 482/2024."""
    from lawvm.tools.certificate_bundle import compile_seam_row_runtime

    return compile_seam_row_runtime("482/2024")


def _leaf_timeline_addresses(runtime: Any) -> list[LegalAddress]:
    return sorted(
        (
            addr
            for addr, timeline in runtime.timelines.items()
            if not addr.special
            and timeline.versions
            and timeline.versions[-1].content is not None
            and not any(
                other != addr and other.has_prefix(addr)
                for other in runtime.timelines
            )
        ),
        key=lambda addr: (len(addr.path), str(addr)),
    )


@pytest.fixture(scope="module")
def seam_witness_482(runtime_482: Any) -> _SeamRuntimeWitness:
    """Graft the synthetic witnesses into the live runtime (once)."""
    from lawvm.core.temporal_scheduler import (
        TemporalScheduleDelta,
        TemporalWriteInterval,
    )
    from lawvm.timeline_integrity import TimelineBreak

    leaves = _leaf_timeline_addresses(runtime_482)
    assert len(leaves) >= 2, "need one graft parent and one break target"
    parent = leaves[0]
    break_target = LegalAddress(path=(("section", "2"),))
    if parent.has_prefix(break_target):
        break_target = LegalAddress(path=(("section", "1"),))
    assert break_target in runtime_482.timelines
    child = LegalAddress(path=(*parent.path, ("subsection", "99")))
    grafted = dict(runtime_482.timelines)
    grafted[child] = ProvisionTimeline(
        address=child,
        versions=[
            ProvisionVersion(
                effective=runtime_482.timelines[parent].versions[0].effective,
                enacted=runtime_482.timelines[parent].versions[0].effective,
                content=_mat_subsection(
                    "99", "synthetic descendant overlay for the witness"
                ),
            )
        ],
    )
    target_effective = "2025-07-02"
    section_label = next(
        label for kind, label in break_target.path if kind == "section"
    )
    chapter_label = next(
        (label for kind, label in break_target.path if kind == "chapter"), ""
    )
    synthetic_break = TimelineBreak(
        amendment_id="2024/482",
        diagnostic_code="APPLY.OCCUPANCY_POLICY_VIOLATION",
        scope="address",
        target_unit_kind="section",
        target_section=section_label,
        target_chapter=chapter_label,
        effective=target_effective,
        reason="absent",
        target_address=break_target,
        op_id="test.occupancy:first",
    )
    breaks = (synthetic_break, dataclasses.replace(synthetic_break, op_id="test.occupancy:second"))
    synthetic_delta = TemporalScheduleDelta(
        schedule_status="materialized",
        scheduled_version_id="test.synthetic_scheduled_version",
        interval=TemporalWriteInterval(
            write_id="test.synthetic_write",
            op_id="test.synthetic_op",
            fold_sequence=0,
            target_address=break_target,
            action="insert",
            effective=target_effective,
            expires="",
            enacted=target_effective,
            variant_kind="temporary",
            payload_hash="",
            source_work_id="9999/2024",
            source_locator="",
            receipt_id="",
            origin_rule_id="test.synthetic_window_rule",
        ),
        diagnostic_code="APPLY.OCCUPANCY_POLICY_VIOLATION",
        occupant_source_work_id="9999/2024",
        occupant_effective="",
        occupant_op_id="test.synthetic_occupant",
    )
    return _SeamRuntimeWitness(
        runtime=dataclasses.replace(
            runtime_482,
            timelines=grafted,
            timeline_breaks=(*runtime_482.timeline_breaks, *breaks),
            temporal_schedule_deltas=(
                *runtime_482.temporal_schedule_deltas,
                synthetic_delta,
            ),
            spec_version="0.5",
        ),
        parent_address=parent,
        break_address=break_target,
        breaks=breaks,
    )


@pytest.fixture(scope="module")
def materialization_bundle(
    tmp_path_factory: pytest.TempPathFactory, seam_witness_482: _SeamRuntimeWitness
) -> Path:
    """A bundle whose rows come from the grafted LIVE runtime witnesses.

    Row production goes through ``compile_seam_row_runtime`` (the live
    provision-state runtime waist); this fixture monkeypatches that ONE name
    so the compiled runtime additionally carries the synthetic descendant
    overlay (materialization witness) and the synthetic unresolved break +
    scheduler delta (temporal witness).
    """
    import lawvm.tools.certificate_bundle as cb
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("certbundle_materialization")
    out = root / "482_2024_materialization"
    try:
        mp.setattr(
            cb, "compile_seam_row_runtime", lambda statute_id, *, spec_version: seam_witness_482.runtime
        )
        # The grafted break is intentionally outside the real replay result,
        # so the ordinary writer self-check must wait until this fixture has
        # committed the bundle-local inclusion match and an explicit C-2
        # blocking residual below.
        mp.setattr(cb, "verify_bundle", lambda bundle_dir: {})
        build_certificate_bundle(
            "482/2024",
            out,
            granularity="section",
            graph_store_root=root / "provenance_graph",
            provision_state_spec_version="0.5",
        )
    finally:
        mp.undo()

    _append_timeline_findings(out, [
        {
            "diagnostic_code": item.diagnostic_code,
            "role": "observation",
            "blocking": False,
            "scope": {"address": None, "date_range": ["2024-07-22", None]},
            "source_refs": ["fi.finlex.alkup.2024.482"],
            "phase": "apply",
            "timeline_source_work_id": item.amendment_id,
            "detail": {
                "target_address": legal_address_wire(item.target_address),
                "current_occupancy": item.reason,
                "incoming_source_statute": item.amendment_id,
                "incoming_effective": item.effective,
                "op_id": item.op_id,
            },
        }
        for item in seam_witness_482.breaks
    ])
    # This explicit residual supplies the fixture's C-2 witness.
    _append_blocking_residual(out)
    verify_bundle(out)
    return out


def _append_timeline_findings(out: Path, added_rows: Sequence[JsonObj]) -> None:
    finding_path = out / "residue/findings.jsonl"
    finding_rows = [json.loads(line) for line in finding_path.read_text(encoding="utf-8").splitlines()]
    for row in added_rows:
        finding_rows.append({**row, "finding_id": leaf_hash(D_FINDING_LEDGER + ".id", row)})
    finding_path.write_text(
        "\n".join(
            canonical_json_bytes(row).decode("ascii") for row in finding_rows
        )
        + "\n",
        encoding="utf-8",
    )
    envelope = _envelope(out)
    finding_root = set_root(
        D_FINDING_LEDGER,
        [leaf_hash(D_FINDING_LEDGER, row) for row in finding_rows],
    )
    envelope["artifacts"]["finding_ledger"]["root"] = finding_root
    envelope["roots"]["finding_root"] = finding_root
    envelope.pop("certificate_id", None)
    certificate_id = leaf_hash(D_CERT_ROOT, envelope)
    envelope["certificate_id"] = certificate_id
    (out / "certificate.json").write_text(
        json.dumps(envelope, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    wrappers = _seam_wrappers(out)
    for wrapper in wrappers:
        wrapper["certificate"]["certificate_id"] = certificate_id
        wrapper["certificate"]["certificate_root"] = certificate_id
    _write_seam_wrappers(out, wrappers)


def _seam_wrappers(bundle_dir: Path) -> list[JsonObj]:
    return [
        json.loads(line)
        for line in (bundle_dir / "projections/seam_rows.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]


def _write_seam_wrappers(bundle_dir: Path, wrappers: list[JsonObj]) -> None:
    (bundle_dir / "projections/seam_rows.jsonl").write_text(
        "\n".join(canonical_json_bytes(w).decode("ascii") for w in wrappers) + "\n",
        encoding="utf-8",
    )


def _materialization_wrappers(bundle_dir: Path) -> list[JsonObj]:
    return [
        wrapper
        for wrapper in _seam_wrappers(bundle_dir)
        if "materialization_integrity" in wrapper["projection_payload"]
    ]


def _reroot_after_seam_row_forge(bundle_dir: Path) -> None:
    """Recompute parentage + seam/projection/cert roots after a payload edit.

    Mirrors a COMPLETE attacker (cf. ``_reroot_after_policy_forge``) who
    edits a committed seam state row and recomputes every dependent root so
    the bundle stays internally consistent — the row-level shared-codec /
    derived_state_hash verification must then be the SOLE remaining betrayal.
    """
    cert_path = bundle_dir / "certificate.json"
    specs = json.loads(
        (bundle_dir / "policy/projection_specs.json").read_text(encoding="utf-8")
    )
    excluded = specs["projections"]["seam"]["hash_excluded_members"]
    wrappers = _seam_wrappers(bundle_dir)
    hashes: list[str] = []
    for wrapper in wrappers:
        projection_hash = projection_payload_hash(wrapper["projection_payload"], excluded)
        wrapper["certificate"]["projection_hash"] = projection_hash
        hashes.append(projection_hash)
    seam_root = set_root(D_PROJECTION_SEAM, hashes)
    env = json.loads(cert_path.read_text(encoding="utf-8"))
    env["artifacts"]["seam_projection_rows"]["root"] = seam_root
    env["roots"]["projection_root"] = leaf_hash(
        D_PROJECTION_ROOT, {"seam": seam_root, "dump": None, "transition_graph": None}
    )
    env.pop("certificate_id", None)
    new_cert_root = leaf_hash(D_CERT_ROOT, env)
    env["certificate_id"] = new_cert_root
    cert_path.write_text(
        json.dumps(env, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    for wrapper in wrappers:
        wrapper["certificate"]["certificate_id"] = new_cert_root
        wrapper["certificate"]["certificate_root"] = new_cert_root
    _write_seam_wrappers(bundle_dir, wrappers)


def _selected_wrapper(wrappers: list[JsonObj]) -> JsonObj:
    return next(
        wrapper
        for wrapper in wrappers
        if wrapper["projection_payload"]["provision_status"] == "selected"
    )


def _selected_wrapper_without_materialization(wrappers: list[JsonObj]) -> JsonObj:
    without = [
        wrapper
        for wrapper in wrappers
        if wrapper["projection_payload"]["provision_status"] == "selected"
        and "materialization_integrity" not in wrapper["projection_payload"]
    ]
    return without[0] if without else _selected_wrapper(wrappers)


def _wrapper_without_materialization(wrappers: list[JsonObj]) -> JsonObj:
    """A row with no value-bearing materialization account.

    At the coarser section frontier every selected row carries a clean
    materialization account; the expired rows remain value-free and are the
    correct fixture for forge tests that need the codec's later checks.
    """
    return next(
        wrapper
        for wrapper in wrappers
        if "materialization_integrity" not in wrapper["projection_payload"]
    )


def _withhold_selected_payload_value(payload: JsonObj) -> None:
    payload["version"] = None
    payload["text"] = {"rendered": "", "available": False}
    payload.pop("content_derivation", None)
    payload["hashes"]["content_hash"] = ""
    if "structured_content_hash" in payload["hashes"]:
        payload["hashes"]["structured_content_hash"] = ""


def _timeline_break_wire(
    *,
    amendment_id: str,
    diagnostic_code: str,
    effective: str,
    target_section: str,
) -> JsonObj:
    return {
        "amendment_id": amendment_id,
        "diagnostic_code": diagnostic_code,
        "scope": "address",
        "target_unit_kind": "section",
        "target_section": target_section,
        "target_chapter": "",
        "effective": effective,
        "reason": "target_not_found",
    }


def _relabel_as_timeline_unverified(
    payload: JsonObj,
    *,
    amendment_id: str,
    diagnostic_code: str,
    effective: str = "2020-01-01",
) -> None:
    _withhold_selected_payload_value(payload)
    payload["provision_status"] = "timeline_unverified"
    target_section = next(
        segment["label"]
        for segment in payload["resolved_address"]["path"]
        if segment["kind"] == "section"
    )
    timeline_break = _timeline_break_wire(
        amendment_id=amendment_id,
        diagnostic_code=diagnostic_code,
        effective=effective,
        target_section=target_section,
    )
    if payload["spec_version"] == "0.5":
        timeline_break.update(target_address=None, op_id=None)
    payload["timeline_broken_at"] = {
        "amendment_id": amendment_id,
        "diagnostic_code": diagnostic_code,
    }
    payload["timeline_integrity"] = {
        "timeline_status": "timeline_broken",
        "blocking": True,
        "broken_at": timeline_break,
        "breaks": [timeline_break],
    }


def _set_wrapper_status(
    bundle_dir: Path,
    wrappers: list[JsonObj],
    wrapper: JsonObj,
    new_status: str,
) -> None:
    old_status = wrapper["certification_status"]
    if old_status == new_status:
        return
    envelope = _envelope(bundle_dir)
    coverage = envelope["projection_coverage"]["seam"]
    if old_status == "blocked":
        coverage["blocked_row_count"] -= 1
    if new_status == "blocked":
        coverage["blocked_row_count"] += 1
    wrapper["certification_status"] = new_status
    if coverage["blocked_row_count"]:
        envelope["certificate_status"] = "blocked"
    elif any(row["certification_status"] == "qualified" for row in wrappers):
        envelope["certificate_status"] = "qualified"
    else:
        envelope["certificate_status"] = "clean"
    (bundle_dir / "certificate.json").write_text(
        json.dumps(envelope, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )


@_corpus_skip
def test_bundle_refuses_rerooted_selected_to_expired_without_expiry_evidence(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "selected_to_expired"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper(wrappers)
    payload = target["projection_payload"]
    assert payload["version"] is not None
    assert payload["text"]["available"] is True
    assert "expiry" not in payload
    payload["provision_status"] = "expired"
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "confirmed")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(BundleSelfCheckError, match="expired must not carry a version"):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_rerooted_selected_to_timeline_blocker_without_evidence(
    bundle_482: Path, tmp_path: Path
) -> None:
    """A self-declared blocker cannot satisfy BOOT-01 C-2."""
    forged = tmp_path / "selected_to_timeline_blocker"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper(wrappers)
    payload = target["projection_payload"]
    assert payload["version"] is not None
    assert "timeline_integrity" not in payload
    payload["provision_status"] = "timeline_unverified"
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "blocked")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError, match="timeline_unverified must not carry a version"
    ):
        verify_bundle(forged)


@_corpus_skip
@pytest.mark.parametrize(
    ("member", "invented_value", "expected_diagnostic"),
    (
        ("effective", "invented-effective-date", "version.effective"),
        ("content_state", "invented-content-state", "version.content_state"),
        ("variant_kind", "invented-variant-kind", "version.variant_kind"),
    ),
)
def test_bundle_refuses_rerooted_selected_with_invalid_version_values(
    bundle_482: Path,
    tmp_path: Path,
    member: str,
    invented_value: str,
    expected_diagnostic: str,
) -> None:
    forged = tmp_path / f"selected_invalid_{member}"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    payload = _selected_wrapper(wrappers)["projection_payload"]
    version = payload["version"]
    assert version is not None
    version[member] = invented_value
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(BundleSelfCheckError, match=expected_diagnostic):
        verify_bundle(forged)


@_corpus_skip
@pytest.mark.parametrize(
    ("mutation", "expected_diagnostic"),
    (
        ("review_foreign_identity", "payload statute_id.*certificate subject"),
        ("payload_jurisdiction", "payload jurisdiction.*certificate subject"),
        ("query_statute_id", "query.statute_id.*payload statute_id"),
        ("query_provision", "query.provision.*universe.address"),
        ("query_as_of", "query.as_of.*universe.interval start"),
        ("query_type", "query.query_type.*pinned governing profile"),
        ("territory", "query.territory.*pinned null-territory profile"),
        ("resolved_address", "resolved_address.*universe.address"),
    ),
)
def test_bundle_refuses_rerooted_foreign_subject_selector_identity(
    bundle_482: Path,
    tmp_path: Path,
    mutation: str,
    expected_diagnostic: str,
) -> None:
    """Every subject/query/universe join survives a complete reroot attack."""
    forged = tmp_path / f"foreign_identity_{mutation}"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    payload = _selected_wrapper_without_materialization(wrappers)[
        "projection_payload"
    ]
    if mutation == "review_foreign_identity":
        payload["statute_id"] = "999/9999"
        payload["query"]["statute_id"] = "999/9999"
        payload["query"]["provision"] = "section:999"
    elif mutation == "payload_jurisdiction":
        payload["jurisdiction"] = "xx"
    elif mutation == "query_statute_id":
        payload["query"]["statute_id"] = "999/9999"
    elif mutation == "query_provision":
        payload["query"]["provision"] = "section:999"
    elif mutation == "query_as_of":
        payload["query"]["as_of"] = "2024-07-23"
    elif mutation == "query_type":
        payload["query"]["query_type"] = "in_force"
    elif mutation == "territory":
        payload["query"]["territory"] = "fabricated-territory"
    else:
        payload["resolved_address"]["text"] = "section:999"
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(BundleSelfCheckError, match=expected_diagnostic):
        verify_bundle(forged)


@_corpus_skip
@pytest.mark.parametrize(
    ("invented_end", "expected_diagnostic"),
    (
        (
            "9999-12-31",
            "interval end does not match the committed boundary list",
        ),
        ("2024-02-30", "interval end must be a real YYYY-MM-DD date"),
    ),
)
def test_bundle_refuses_rerooted_invented_interval_end(
    bundle_482: Path,
    tmp_path: Path,
    invented_end: str,
    expected_diagnostic: str,
) -> None:
    forged = tmp_path / f"invented_interval_end_{invented_end}"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper_without_materialization(wrappers)
    target["universe"]["interval"][1] = invented_end
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(BundleSelfCheckError, match=expected_diagnostic):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_rerooted_future_expiry_claim(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "future_expiry_claim"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper_without_materialization(wrappers)
    payload = target["projection_payload"]
    _withhold_selected_payload_value(payload)
    payload["provision_status"] = "expired"
    payload["valid_until"] = "2999-12-30"
    payload["expires"] = "2999-12-31"
    payload["expiry"] = {
        "kind": "fixed_term_statute",
        "scope": "whole_statute",
        "source_statute": payload["statute_id"],
        "valid_until": "2999-12-30",
        "expires_on": "2999-12-31",
    }
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "confirmed")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="valid_until < expires <= query.as_of",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_rerooted_authored_expiry_as_confirmed(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "authored_expiry_as_confirmed"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _wrapper_without_materialization(wrappers)
    payload = target["projection_payload"]
    as_of = date.fromisoformat(payload["query"]["as_of"])
    expires = as_of
    valid_until = as_of - timedelta(days=1)
    _withhold_selected_payload_value(payload)
    payload["provision_status"] = "expired"
    payload["valid_until"] = valid_until.isoformat()
    payload["expires"] = expires.isoformat()
    payload["expiry"] = {
        "kind": "fixed_term_statute",
        "scope": "whole_statute",
        "source_statute": payload["statute_id"],
        "valid_until": valid_until.isoformat(),
        "expires_on": expires.isoformat(),
    }
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "confirmed")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="does not re-derive.*expects 'qualified'",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_duplicate_universe_identity_row(
    bundle_482: Path, tmp_path: Path
) -> None:
    """Two different value-bearing rows for ONE complete
    (address, start, end) identity, balanced by omitted_row_count=-1, were
    accepted by both checkers — the duplicate vanished in the set while the
    negative omission balanced the arithmetic. Both checkers now refuse."""
    forged = tmp_path / "duplicate_identity_row"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper_without_materialization(wrappers)
    duplicate = json.loads(json.dumps(target))
    duplicate_payload = duplicate["projection_payload"]
    duplicate_payload["version"]["effective"] = "2000-01-01"
    duplicate_payload["hashes"]["derived_state_hash"] = (
        seam_payload_derived_state_hash(duplicate_payload)
    )
    wrappers.append(duplicate)
    _write_seam_wrappers(forged, wrappers)
    cert_path = forged / "certificate.json"
    env = json.loads(cert_path.read_text(encoding="utf-8"))
    env["projection_coverage"]["seam"]["row_count"] += 1
    env["projection_coverage"]["seam"]["omitted_row_count"] -= 1
    cert_path.write_text(
        json.dumps(env, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError, match="duplicate seam row for universe identity"
    ):
        verify_bundle(forged)

    # The independent checker must not share the cardinality omission.
    result = check_certificate_bundle(forged)
    assert result.status is CertificateEnvelopeCheckStatus.INVALID
    assert any(
        "duplicate seam row" in violation.detail
        or "projection coverage" in violation.detail
        for violation in result.violations
    ), [item.to_canonical_dict() for item in result.violations]


@_corpus_skip
def test_bundle_refuses_negative_omission_count(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "negative_omission_count"
    shutil.copytree(bundle_482, forged)
    cert_path = forged / "certificate.json"
    env = json.loads(cert_path.read_text(encoding="utf-8"))
    env["projection_coverage"]["seam"]["omitted_row_count"] = -1
    cert_path.write_text(
        json.dumps(env, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError, match="must be an exact non-negative integer"
    ):
        verify_bundle(forged)

    result = check_certificate_bundle(forged)
    assert result.status is CertificateEnvelopeCheckStatus.INVALID
    assert any(
        "projection coverage" in violation.detail for violation in result.violations
    ), [item.to_canonical_dict() for item in result.violations]


@_corpus_skip
def test_bundle_refuses_rerooted_selected_future_effective_version(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "future_effective_version"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    payload = _selected_wrapper_without_materialization(wrappers)[
        "projection_payload"
    ]
    payload["version"]["effective"] = "2999-01-01"
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="version.effective <= query.as_of",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_rerooted_invented_timeline_break_vocabulary(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "invented_timeline_break"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper_without_materialization(wrappers)
    payload = target["projection_payload"]
    _relabel_as_timeline_unverified(
        payload,
        amendment_id="invented/9999",
        diagnostic_code="INVENTED.BLOCKER",
    )
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "blocked")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="registered timeline-break vocabulary",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_unmatched_timeline_bundle_ledger_identity(
    bundle_482: Path, tmp_path: Path
) -> None:
    # Start with a genuine blocking residual so C-2 is independently satisfied;
    # the typed row must still pass its bundle-local inclusion consistency join.
    forged = _blocked_bundle(bundle_482, tmp_path / "unmatched_timeline_identity")
    wrappers = _seam_wrappers(forged)
    target = _wrapper_without_materialization(wrappers)
    payload = target["projection_payload"]
    _relabel_as_timeline_unverified(
        payload,
        amendment_id="invented/9999",
        diagnostic_code="APPLY.FAILED_OPERATION",
    )
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "blocked")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="does not match its separately hash-committed bundle-local",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_local_timeline_match_cannot_satisfy_c2(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "bundle_local_timeline_match"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _wrapper_without_materialization(wrappers)
    payload = target["projection_payload"]
    amendment_id = "9999/9999"
    diagnostic_code = "APPLY.FAILED_OPERATION"
    _relabel_as_timeline_unverified(
        payload,
        amendment_id=amendment_id,
        diagnostic_code=diagnostic_code,
    )
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "blocked")
    _write_seam_wrappers(forged, wrappers)

    target_section = next(
        segment["label"]
        for segment in payload["resolved_address"]["path"]
        if segment["kind"] == "section"
    )
    finding_path = forged / "residue/findings.jsonl"
    finding_rows = [
        json.loads(line)
        for line in finding_path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    bundle_local_match: JsonObj = {
        "diagnostic_code": diagnostic_code,
        "role": "observation",
        "blocking": False,
        "scope": {"address": None, "date_range": ["2999-01-01", None]},
        "source_refs": ["fi.finlex.alkup.9999.9999"],
        "phase": "apply",
        "detail": {
            "amendment_id": amendment_id,
            "target_unit_kind": "section",
            "target_section": target_section,
            "target_chapter": "",
            "reason_code": "target_not_found",
        },
    }
    bundle_local_match["finding_id"] = leaf_hash(
        D_FINDING_LEDGER + ".id", bundle_local_match
    )
    finding_rows.append(bundle_local_match)
    assert _projection_status_matches_bundle_ledger(
        payload,
        finding_rows=finding_rows,
        residual_rows=[],
    )
    finding_path.write_text(
        "\n".join(
            canonical_json_bytes(row).decode("ascii") for row in finding_rows
        )
        + "\n",
        encoding="utf-8",
    )
    envelope = _envelope(forged)
    finding_root = set_root(
        D_FINDING_LEDGER,
        [leaf_hash(D_FINDING_LEDGER, row) for row in finding_rows],
    )
    envelope["artifacts"]["finding_ledger"]["root"] = finding_root
    envelope["roots"]["finding_root"] = finding_root
    (forged / "certificate.json").write_text(
        json.dumps(envelope, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="projection rows are unavailable for BOOT-01 item C-2",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_address_not_found_for_exact_served_universe_member(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "served_member_address_not_found"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    target = _selected_wrapper_without_materialization(wrappers)
    payload = target["projection_payload"]
    _withhold_selected_payload_value(payload)
    payload["provision_status"] = "address_not_found"
    payload["resolved_address"] = None
    payload["selection"] = None
    payload["address_candidates"] = []
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _set_wrapper_status(forged, wrappers, target, "blocked")
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(
        BundleSelfCheckError,
        match="contradicts its exact wrapper universe member",
    ):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_rerooted_payload_projection_identity_swap(
    bundle_482: Path, tmp_path: Path
) -> None:
    forged = tmp_path / "payload_projection_identity_swap"
    shutil.copytree(bundle_482, forged)
    wrappers = _seam_wrappers(forged)
    payload = _selected_wrapper(wrappers)["projection_payload"]
    payload["schema"] = "lawvm.forged_state.v99"
    payload["spec_version"] = "99.0"
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)

    with pytest.raises(BundleSelfCheckError, match="parentage projection identity"):
        verify_bundle(forged)


@_corpus_skip
def test_verify_bundle_refuses_non_object_seam_wrapper_as_typed_error(
    bundle_482: Path, tmp_path: Path
) -> None:
    malformed = tmp_path / "non_object_seam_wrapper"
    shutil.copytree(bundle_482, malformed)
    (malformed / "projections/seam_rows.jsonl").write_text(
        "[]\n",
        encoding="utf-8",
    )

    with pytest.raises(BundleSelfCheckError, match="wrapper must be an object"):
        verify_bundle(malformed)


@_corpus_skip
@pytest.mark.parametrize("missing_member", ("universe", "certificate"))
def test_verify_bundle_refuses_missing_seam_wrapper_member_as_typed_error(
    bundle_482: Path, tmp_path: Path, missing_member: str
) -> None:
    malformed = tmp_path / f"missing_seam_wrapper_{missing_member}"
    shutil.copytree(bundle_482, malformed)
    wrappers = _seam_wrappers(malformed)
    wrappers[0].pop(missing_member)
    _write_seam_wrappers(malformed, wrappers)

    with pytest.raises(BundleSelfCheckError, match=f"missing=\\['{missing_member}'\\]"):
        verify_bundle(malformed)


@_corpus_skip
def test_bundle_state_row_carries_materialization_projection_and_verifies(
    materialization_bundle: Path,
) -> None:
    rows = _materialization_wrappers(materialization_bundle)
    assert rows, "no bundle state row attempted a whole-statute materialization"
    for wrapper in rows:
        payload = wrapper["projection_payload"]
        projection = payload["materialization_integrity"]
        assert projection["projection_schema"] == (
            "lawvm.materialization_integrity_projection.v1"
        )
        # The shared codec accepts the row and the recorded consumer hash
        # recomputes from the §3 preimage (all expectations dynamic).
        check_seam_row_state_payload(payload)
        assert (
            seam_payload_derived_state_hash(payload)
            == payload["hashes"]["derived_state_hash"]
        )
        blocking = projection["blocking_status"] == "blocking"
        assert (payload["provision_status"] == "materialization_unverified") == blocking
        if blocking:
            assert wrapper["certification_status"] == "blocked"
    verify_bundle(materialization_bundle)


@_corpus_skip
def test_bundle_refuses_tampered_projection_in_state_row(
    materialization_bundle: Path, tmp_path: Path
) -> None:
    tampered = tmp_path / "tampered_projection_row"
    shutil.copytree(materialization_bundle, tampered)
    wrappers = _seam_wrappers(tampered)
    target = next(
        w for w in wrappers if "materialization_integrity" in w["projection_payload"]
    )
    projection = target["projection_payload"]["materialization_integrity"]
    if projection["blocking_causes"]:
        # Swap the cause to a REGISTERED-but-different rule id; the
        # projection stays codec-coherent (closed rule-id relation
        # satisfied), so only the hash recompute can betray it.
        assert projection["blocking_causes"][0]["rule_id"] != "timeline.ambiguous_suffix"
        projection["blocking_causes"][0]["rule_id"] = "timeline.ambiguous_suffix"
    else:
        # Swap between two VALUE-BEARING clean dispositions; the row stays
        # coherent under the closed clean-state relations (both are legal
        # under selected), so only the hash recompute can betray it.
        original = projection["value_disposition"]
        assert original in ("substituted", "equal_no_substitution")
        projection["value_disposition"] = (
            "substituted" if original != "substituted" else "equal_no_substitution"
        )
    _write_seam_wrappers(tampered, wrappers)
    _reroot_after_seam_row_forge(tampered)
    with pytest.raises(BundleSelfCheckError, match="derived_state_hash"):
        verify_bundle(tampered)


@_corpus_skip
def test_bundle_refuses_stale_derived_state_hash(
    materialization_bundle: Path, tmp_path: Path
) -> None:
    stale_dir = tmp_path / "stale_state_hash"
    shutil.copytree(materialization_bundle, stale_dir)
    wrappers = _seam_wrappers(stale_dir)
    target = next(
        w for w in wrappers if "materialization_integrity" in w["projection_payload"]
    )
    payload = target["projection_payload"]
    # A well-formed but WRONG hash, derived dynamically (never a pinned
    # literal): the recompute over a perturbed preimage cannot equal the
    # recompute over the stored one.
    stale = seam_payload_derived_state_hash(
        dict(payload, provision_status="absent")
    )
    assert stale != payload["hashes"]["derived_state_hash"]
    payload["hashes"]["derived_state_hash"] = stale
    _write_seam_wrappers(stale_dir, wrappers)
    _reroot_after_seam_row_forge(stale_dir)
    with pytest.raises(BundleSelfCheckError, match="derived_state_hash"):
        verify_bundle(stale_dir)


# ---------------------------------------------------------------------------
# Live-runtime parity: bundle rows equal the live seam for the identical
# query, including the temporal inputs (scheduled timelines, unresolved
# breaks, scheduler deltas) the hand-assembled row build used to drop
# ---------------------------------------------------------------------------


def _live_payload_view(payload: JsonObj) -> JsonObj:
    """Payload minus the declared run-provenance ``engine`` block (§3.4)."""
    return {key: value for key, value in payload.items() if key != "engine"}


@_corpus_skip
def test_unpatched_bundle_rows_match_independent_live_runtime(
    bundle_482: Path,
) -> None:
    """Exercise production row delegation without patching its wrapper."""
    from lawvm.provision_state import compile_provision_state_runtime

    runtime = compile_provision_state_runtime(statute_id="482/2024")
    wrappers = _seam_wrappers(bundle_482)
    assert wrappers
    for wrapper in wrappers:
        universe = wrapper["universe"]
        live = runtime.resolve(
            provision=universe["address"],
            as_of=universe["interval"][0],
            jurisdiction="fi",
            query_type="governing",
            territory=None,
        )
        payload = wrapper["projection_payload"]
        assert payload["provision_status"] == live["provision_status"]
        assert (
            payload["hashes"]["derived_state_hash"]
            == live["hashes"]["derived_state_hash"]
        )
        assert _live_payload_view(payload) == _live_payload_view(live)


@_corpus_skip
@pytest.mark.slow
def test_real_1326_2010_timeline_refusal_matches_independent_live_runtime(
) -> None:
    """Pin the motivating temporal-refusal specimen through the row runtime.

    The complete writer currently refuses 1326/2010 at its earlier, unrelated
    materialization-coverage gate (four unowned-signal violations), before any
    row is emitted. The unpatched 482/2024 test above pins the end-to-end writer
    loop; this real witness independently pins the exact production row runtime
    the loop calls, without weakening or monkeypatching that upstream refusal.
    """
    from lawvm.provision_state import compile_provision_state_runtime
    from lawvm.tools.certificate_bundle import compile_seam_row_runtime

    row_runtime = compile_seam_row_runtime("1326/2010")
    runtime = compile_provision_state_runtime(statute_id="1326/2010")
    payload = row_runtime.resolve(
        provision="chapter:8/section:78c",
        as_of="2023-03-01",
        jurisdiction="fi",
        query_type="governing",
        territory=None,
    )
    live = runtime.resolve(
        provision="chapter:8/section:78c",
        as_of="2023-03-01",
        jurisdiction="fi",
        query_type="governing",
        territory=None,
    )
    assert live["provision_status"] == "timeline_unverified"
    assert payload["provision_status"] == live["provision_status"]
    assert (
        payload["hashes"]["derived_state_hash"]
        == live["hashes"]["derived_state_hash"]
    )


@_corpus_skip
def test_bundle_rows_serve_the_live_runtime_temporal_state(
    materialization_bundle: Path, seam_witness_482: _SeamRuntimeWitness
) -> None:
    """Parity with the live runtime waist for the identical query.

    The synthetic temporal witness (an unresolved timeline break + a
    scheduler delta on one real address) pins the failure shape of the
    hand-assembled row build: the live seam refuses `timeline_unverified`
    where a raw-timeline row build would have asserted a state. Every
    witness-address bundle row must equal the live runtime's payload —
    status, derived_state_hash, and the whole hash view — for the identical
    query, and must certify as blocked.
    """
    wrappers = _seam_wrappers(materialization_bundle)
    runtime = seam_witness_482.runtime
    break_path: list[str] = []
    for kind, label in seam_witness_482.break_address.path:
        break_path.append(f"{kind}:{label}")
        if kind == "section":
            break
    break_addr = "/".join(break_path)
    break_rows = [w for w in wrappers if w["universe"]["address"] == break_addr]
    assert break_rows, "temporal-witness address emitted no bundle rows"
    assert "2025-07-02" in {wrapper["universe"]["interval"][0] for wrapper in break_rows}
    for wrapper in break_rows:
        payload = wrapper["projection_payload"]
        live = runtime.resolve(
            provision=wrapper["universe"]["address"],
            as_of=wrapper["universe"]["interval"][0],
            jurisdiction="fi",
            query_type="governing",
            territory=None,
        )
        governs = wrapper["universe"]["interval"][0] >= "2025-07-02"
        expect = "timeline_unverified" if governs else "selected"
        assert payload["provision_status"] == live["provision_status"] == expect
        assert (
            payload["hashes"]["derived_state_hash"]
            == live["hashes"]["derived_state_hash"]
        )
        assert _live_payload_view(payload) == _live_payload_view(live)
        assert payload["timeline_integrity"]["blocking"] is governs
        assert [item["op_id"] for item in payload["timeline_integrity"]["breaks"]] == [
            "test.occupancy:first", "test.occupancy:second",
        ]
        if governs:
            assert payload["version"] is None
            assert wrapper["certification_status"] == "blocked"
        # At the section frontier the synthetic scheduler delta is attached to
        # a descendant subsection; the section row's live payload may omit that
        # descendant-only schedule shape. The row/live parity above is the
        # invariant under test here; the subsection-granular delta path is
        # covered by the live runtime consumer tests.
        if "temporal_schedule" in payload:
            assert payload["temporal_schedule"]["deltas"]
    # A non-witness sample row matches the live runtime bit-for-bit too —
    # parity is a property of the shared waist, not of the witness.
    other = next(
        w for w in wrappers if w["universe"]["address"] != break_addr
    )
    live_other = runtime.resolve(
        provision=other["universe"]["address"],
        as_of=other["universe"]["interval"][0],
        jurisdiction="fi",
        query_type="governing",
        territory=None,
    )
    assert _live_payload_view(other["projection_payload"]) == _live_payload_view(
        live_other
    )


@_corpus_skip
@pytest.mark.parametrize("change", ("advance", "restore_selection", "drop_distinct", "drop_warning"))
def test_draft_bundle_rejects_changed_dated_occupancy_population(
    draft_bundle_482: Path, materialization_bundle: Path, tmp_path: Path, change: str,
) -> None:
    forged = tmp_path / change
    shutil.copytree(materialization_bundle, forged)
    wrappers = _seam_wrappers(forged)
    as_of = "2024-07-22" if change in {"advance", "drop_warning"} else "2025-07-22"
    target = next(
        row for row in wrappers
        if "timeline_integrity" in row["projection_payload"] and row["universe"]["interval"][0] == as_of
    )
    payload = target["projection_payload"]
    if change in {"drop_warning", "restore_selection"}:
        clean = next(row for row in _seam_wrappers(draft_bundle_482) if row["universe"] == target["universe"])
        target["projection_payload"] = payload = clean["projection_payload"]
        assert payload["provision_status"] == "selected"
        _set_wrapper_status(forged, wrappers, target, clean["certification_status"])
    elif change == "drop_distinct":
        payload["timeline_integrity"]["breaks"].pop()
    else:
        assert payload["provision_status"] == "selected"
        _withhold_selected_payload_value(payload)
        payload.pop("materialization_integrity", None)
        payload["provision_status"] = "timeline_unverified"
        block = payload["timeline_integrity"]
        block["blocking"] = True
        for item in (block["broken_at"], *block["breaks"]):
            item["effective"] = as_of
        _set_wrapper_status(forged, wrappers, target, "blocked")
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(payload)
    check_seam_row_state_payload(payload)
    _write_seam_wrappers(forged, wrappers)
    _reroot_after_seam_row_forge(forged)
    assert _envelope(forged)["roots"]["finding_root"] == _envelope(materialization_bundle)["roots"]["finding_root"]
    with pytest.raises(BundleSelfCheckError, match="complete dated bundle-local findings"):
        verify_bundle(forged)


@_corpus_skip
@pytest.mark.parametrize(
    ("effective", "ordinal", "diagnostic"),
    (
        ("2025-07-02", False, "committed time axis omits.*2025-07-02"),
        ("2025-07-22", True, "cannot distinguish an ordinal-scoped timeline finding"),
    ),
)
def test_draft_bundle_requires_an_exact_finding_subject(
    draft_bundle_482: Path, tmp_path: Path, effective: str, ordinal: bool, diagnostic: str,
) -> None:
    forged = tmp_path / "missing_timeline_subject"
    shutil.copytree(draft_bundle_482, forged)
    # Both variants retain the same unqualified selected state. The full
    # finding above that state exposes the lost date boundary or occurrence.
    address = LegalAddress(path=(("section", "1"),), ordinals=((0, 2),) if ordinal else ())
    _append_timeline_findings(forged, [{
        "diagnostic_code": "APPLY.OCCUPANCY_POLICY_VIOLATION",
        "role": "observation",
        "blocking": False,
        "scope": {"address": None, "date_range": ["2024-07-22", None]},
        "source_refs": ["fi.finlex.alkup.2024.482"],
        "phase": "apply",
        "timeline_source_work_id": "2024/482",
        "detail": {
            "target_address": legal_address_wire(address),
            "incoming_source_statute": "2024/482",
            "incoming_effective": effective,
            "current_occupancy": "absent",
            "op_id": "test.occupancy:off-axis",
        },
    }])
    with pytest.raises(BundleSelfCheckError, match=diagnostic):
        verify_bundle(forged)


@_corpus_skip
def test_bundle_refuses_relabelled_certification_status(
    materialization_bundle: Path, tmp_path: Path
) -> None:
    """The stored wrapper label is never trusted: verify re-derives it.

    A COMPLETE attacker relabels one blocked row confirmed AND keeps every
    downstream aggregate coherent (blocked_row_count, the §5.2 status fold
    over the stored labels, every dependent root). The §5.5 re-derivation
    from the row's validated seam status is then the sole betrayal.
    """
    forged = tmp_path / "relabelled_certification"
    shutil.copytree(materialization_bundle, forged)
    wrappers = _seam_wrappers(forged)
    blocked = [w for w in wrappers if w["certification_status"] == "blocked"]
    assert len(blocked) >= 2, (
        "need a spare blocked row so the forged status fold stays blocked"
    )
    blocked[0]["certification_status"] = "confirmed"
    _write_seam_wrappers(forged, wrappers)
    cert_path = forged / "certificate.json"
    env = json.loads(cert_path.read_text(encoding="utf-8"))
    env["projection_coverage"]["seam"]["blocked_row_count"] -= 1
    cert_path.write_text(
        json.dumps(env, ensure_ascii=True, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    _reroot_after_seam_row_forge(forged)
    with pytest.raises(BundleSelfCheckError, match="does not re-derive"):
        verify_bundle(forged)


# ---------------------------------------------------------------------------
# Coherent-rehash relabelling of a clean no-value outcome (absent→selected)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def target_absent_bundle(
    tmp_path_factory: pytest.TempPathFactory, runtime_482: Any
) -> Path:
    """A bundle carrying a CLEAN-account target-absence state row.

    The composite-parent witness overlay is grafted as in the
    materialization bundle, and ``materialize_pit_ex`` is narrowed (the
    seam's own target-absence witness pattern) so the materialized
    whole-statute tree lacks the selected composite node: the live seam
    then serves the existing non-selected outcome — ``absent`` with the
    clean projection carried at ``value_disposition=no_value`` — and the
    bundle row must commit exactly that.
    """
    import lawvm.provision_state_response as psr
    import lawvm.tools.certificate_bundle as cb
    from lawvm.tools.certificate_bundle import build_certificate_bundle

    leaves = _leaf_timeline_addresses(runtime_482)
    assert leaves, "real runtime carried no live leaf timeline to graft under"
    parent = leaves[0]
    child = LegalAddress(path=(*parent.path, ("subsection", "99")))
    grafted = dict(runtime_482.timelines)
    grafted[child] = ProvisionTimeline(
        address=child,
        versions=[
            ProvisionVersion(
                effective=runtime_482.timelines[parent].versions[0].effective,
                enacted=runtime_482.timelines[parent].versions[0].effective,
                content=_mat_subsection(
                    "99", "synthetic descendant overlay for the witness"
                ),
            )
        ],
    )
    grafted_runtime = dataclasses.replace(runtime_482, timelines=grafted)

    real_materialize = psr.materialize_pit_ex

    def target_dropping(*args: Any, **kwargs: Any) -> Any:
        result = real_materialize(*args, **kwargs)
        empty_statute = dataclasses.replace(
            result.statute,
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        )
        return dataclasses.replace(result, statute=empty_statute)

    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("certbundle_target_absent")
    out = root / "482_2024_target_absent"
    try:
        mp.setattr(cb, "compile_seam_row_runtime", lambda statute_id: grafted_runtime)
        mp.setattr(psr, "materialize_pit_ex", target_dropping)
        build_certificate_bundle(
            "482/2024",
            out,
            granularity="section",
            graph_store_root=root / "provenance_graph",
        )
    finally:
        mp.undo()
    return out


@_corpus_skip
def test_target_absent_bundle_commits_clean_no_value_rows(
    target_absent_bundle: Path,
) -> None:
    # Guard liveness for the flip test below: the witness bundle really
    # carries the clean no-value target-absence outcome, and it verifies.
    rows = [
        w
        for w in _materialization_wrappers(target_absent_bundle)
        if w["projection_payload"]["provision_status"] == "absent"
    ]
    assert rows, "no committed row carries the clean target-absence outcome"
    for wrapper in rows:
        account = wrapper["projection_payload"]["materialization_integrity"]
        assert account["blocking_status"] == "clean"
        assert account["value_disposition"] == "no_value"
        assert wrapper["projection_payload"]["version"] is None
    verify_bundle(target_absent_bundle)


@_corpus_skip
def test_bundle_refuses_coherent_absent_to_selected_rehash(
    target_absent_bundle: Path, tmp_path: Path
) -> None:
    """A COHERENT state-hash rewrite cannot relabel no-law as asserted law.

    The attacker flips a clean no_value row's provision_status
    absent→selected, RECOMPUTES derived_state_hash over the flipped state,
    and faithfully recomputes every dependent root. The shared codec's
    closed CLEAN-state relation (no_value never serves selected) is then
    the sole remaining betrayal — unlike the stale-hash tampers above,
    nothing here is left inconsistent for a hash recompute to catch.
    """
    tampered = tmp_path / "coherent_absent_selected_flip"
    shutil.copytree(target_absent_bundle, tampered)
    wrappers = _seam_wrappers(tampered)
    target = next(
        w
        for w in wrappers
        if "materialization_integrity" in w["projection_payload"]
        and w["projection_payload"]["provision_status"] == "absent"
        and w["projection_payload"]["materialization_integrity"][
            "value_disposition"
        ]
        == "no_value"
    )
    payload = target["projection_payload"]
    payload["provision_status"] = "selected"
    payload["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(
        payload
    )
    _write_seam_wrappers(tampered, wrappers)
    _reroot_after_seam_row_forge(tampered)
    with pytest.raises(BundleSelfCheckError, match="selected requires a version"):
        verify_bundle(tampered)


# These tests control replay/materialization/seam-runtime INPUTS. Actual source
# reads, surface/forest/projection accounts, writer, self-check, test-envelope
# checker and provenance publication remain live. The fixture IR is not derived
# from the bundled482 source: this qualifies the writer's representation cut,
# not source-language meaning, current482 replay or public certification.
def _certificate_source_node(kind: str, label: str | None = None, text: str = "", *children: IRNode) -> IRNode:
    return IRNode(kind=IRNodeKind(kind), label=label, text=text, children=children)


def _certificate_source_body(*children: IRNode, text: str = "") -> IRNode:
    return _certificate_source_node("body", None, text, *children)


def _install_certificate_source_inputs(monkeypatch, trees: tuple[IRNode, ...], *, module=None) -> list[str]:
    from types import SimpleNamespace
    from lawvm.core.stage_result import CoverageCertificate, StageResult
    from lawvm.provision_state import ProvisionStateRuntime
    from lawvm.substrate.transition_graph_replay import ReplayBundle
    import lawvm.tools.certificate_bundle as cb

    if not _CORPUS.exists():
        pytest.skip("controlled certificate source accounts require local finlex.farchive; not a corpus-replay qualification")
    if module is None:
        module = cb
    dates = ["2024-07-22", "2024-08-01"][:len(trees)]
    calls: list[str] = []
    statute = IRStatute(statute_id="2024/482", title="Controlled writer input", body=trees[-1])
    stage = StageResult(value=statute, coverage=CoverageCertificate(unit="controlled-fixture", total=1, owned=1))
    empty = StageResult(value=None, coverage=CoverageCertificate(unit="controlled-empty", total=0))
    content = trees[0].children[0]
    address = LegalAddress(path=(("section", "1"),))
    timelines = {address: ProvisionTimeline(address=address, versions=(ProvisionVersion(effective=dates[0], enacted=dates[0], content=content),))}
    products = SimpleNamespace(structural_stage=empty, canonical_op_stage=empty, apply_outcome_consistency=None)
    result = SimpleNamespace(products=products, write_receipts=(), findings=())
    bundle = ReplayBundle(statute_id="482/2024", engine_id="2024/482", title=statute.title, result=result, lo_ops=[], timelines=timelines, change_dates=dates)
    runtime = ProvisionStateRuntime(statute_id="482/2024", title=statute.title, timelines=timelines, migration_events=(), absence_admission_context=None, base=statute, timeline_breaks=(), temporal_schedule_deltas=(), findings=(), source_xml_provider=lambda _: None)

    def replay(_engine_id, *, as_of: str = "9999-12-31"):
        if as_of == "9999-12-31":
            calls.append("replay")
        return bundle

    def materialize(_bundle, date, _cache):
        calls.append(f"materialize:{date}")
        return trees[dates.index(date)]

    def materialization_stage(_bundle, date, _cache):
        calls.append(f"stage:{date}")
        return stage

    def compiled_runtime(_statute_id):
        calls.append("seam-runtime")
        return runtime

    monkeypatch.setattr(module, "run_engine_replay", replay)
    monkeypatch.setattr(module, "materialize_oracle_tree", materialize)
    monkeypatch.setattr(module, "_fi_materialization_stage", materialization_stage)
    monkeypatch.setattr(module, "compile_seam_row_runtime", compiled_runtime)
    return calls


def _certificate_directory_bytes(path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_certificate_source_admission_refuses_fine_and_retains_coarse(monkeypatch, tmp_path) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    body = _certificate_source_body(_certificate_source_node("section", "1", "Parent original prose.", _certificate_source_node("subsection", "1", "Child text.")))
    calls = _install_certificate_source_inputs(monkeypatch, (body,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        cb.build_certificate_bundle("482/2024", tmp_path / "fine", graph_store_root=tmp_path / "fine-graph")
    assert not (tmp_path / "fine").exists()
    assert not (tmp_path / "fine-graph").exists()
    result = cb.build_certificate_bundle("482/2024", tmp_path / "coarse", granularity="section", graph_store_root=tmp_path / "coarse-graph")
    blob = json.loads((tmp_path / "coarse/materialization/content_blobs.jsonl").read_text())
    assert blob["content_json"]["text"] == "Parent original prose."
    assert blob["content_json"]["children"][0]["text"] == "Child text."
    assert cb.verify_bundle(tmp_path / "coarse")["certificate_root"] == result.roots["certificate_root"]
    assert check_certificate_bundle(tmp_path / "coarse").status is CertificateEnvelopeCheckStatus.VALID
    assert calls == ["replay", "stage:2024-07-22", "materialize:2024-07-22", "replay", "stage:2024-07-22", "materialize:2024-07-22", "seam-runtime"]
    assert result.bundle_dir == str(tmp_path / "coarse")
    assert result.build_id


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("late", [False, True])
def test_certificate_source_refusal_precedes_output_and_build_record(monkeypatch, tmp_path, existing, late) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    good = _certificate_source_body(_certificate_source_node("section", "1", "ordinary"))
    bad = _certificate_source_body(_certificate_source_node("section", "1", "lead", _certificate_source_node("subsection", "1", "child")))
    out = tmp_path / "bundle"
    if existing:
        out.mkdir()
        (out / "prior").write_bytes(b"independently held previous destination")
    before = _certificate_directory_bytes(out)
    calls = _install_certificate_source_inputs(monkeypatch, (good, bad) if late else (bad,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        cb.build_certificate_bundle("482/2024", out, graph_store_root=tmp_path / "graph")
    assert _certificate_directory_bytes(out) == before
    assert out.exists() is existing
    assert not (tmp_path / "graph").exists()
    assert calls == ["replay", f"stage:{'2024-08-01' if late else '2024-07-22'}", "materialize:2024-07-22"] + (["materialize:2024-08-01"] if late else [])


@pytest.mark.parametrize("same_text", [True, False])
def test_certificate_source_collision_refuses_before_keyed_reduction(monkeypatch, tmp_path, same_text) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    body = _certificate_source_body(_certificate_source_node("section", "1", "", _certificate_source_node("subsection", "1", "first")), _certificate_source_node("section", "1/subsection:1", "first" if same_text else "second"))
    _install_certificate_source_inputs(monkeypatch, (body,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_address_collision"):
        cb.build_certificate_bundle("482/2024", tmp_path / "bundle", graph_store_root=tmp_path / "graph")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("kind,text", [("content", " \n\t"), ("num", "1 §"), ("heading", "Heading")])
def test_certificate_source_unrepresented_channel_refuses(monkeypatch, tmp_path, kind, text) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    body = _certificate_source_body(_certificate_source_node("section", "1", "", _certificate_source_node(kind, text=text), _certificate_source_node("subsection", "1", "child")))
    _install_certificate_source_inputs(monkeypatch, (body,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        cb.build_certificate_bundle("482/2024", tmp_path / "bundle", graph_store_root=tmp_path / "graph")


@pytest.mark.parametrize("granularity", ["section", "subsection"])
def test_certificate_root_prose_refuses_without_invented_unit(monkeypatch, tmp_path, granularity) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    body = _certificate_source_body(_certificate_source_node("section", "1", "child"), text="root prose")
    _install_certificate_source_inputs(monkeypatch, (body,))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        cb.build_certificate_bundle("482/2024", tmp_path / "bundle", granularity=granularity, graph_store_root=tmp_path / "graph")


@pytest.mark.parametrize("delimiter", ["\x00", "\x01", "\x02"])
@pytest.mark.parametrize("field", ["label", "text", "nested_text"])
def test_certificate_frozen_field_domain_refuses(monkeypatch, tmp_path, delimiter, field) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    section = _certificate_source_node("section", "1" + delimiter if field == "label" else "1", "unsafe" + delimiter if field == "text" else "", _certificate_source_node("content", text="nested" + delimiter if field == "nested_text" else "ordinary"))
    _install_certificate_source_inputs(monkeypatch, (_certificate_source_body(section),))
    with pytest.raises(TransitionGraphProjectionError, match="structural_hash_reserved_delimiter"):
        cb.build_certificate_bundle("482/2024", tmp_path / "bundle", graph_store_root=tmp_path / "graph")


@pytest.mark.parametrize("text", ["ordinary é 😀\n\r\t", " \n\t", ""])
def test_certificate_supported_text_keeps_original_blob_and_checks(monkeypatch, tmp_path, text) -> None:
    import lawvm.tools.certificate_bundle as cb

    _install_certificate_source_inputs(monkeypatch, (_certificate_source_body(_certificate_source_node("section", "1", text)),))
    out = tmp_path / "bundle"
    cb.build_certificate_bundle("482/2024", out, graph_store_root=tmp_path / "graph")
    blob = json.loads((out / "materialization/content_blobs.jsonl").read_text())
    assert blob["content_json"]["text"] == text
    cb.verify_bundle(out)
    assert check_certificate_bundle(out).status is CertificateEnvelopeCheckStatus.VALID


def test_certificate_guard_disabled_restores_actual_omission(monkeypatch, tmp_path) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import covering_units

    body = _certificate_source_body(_certificate_source_node("section", "1", "Parent original prose.", _certificate_source_node("subsection", "1", "Child text.")))
    _install_certificate_source_inputs(monkeypatch, (body,))
    monkeypatch.setattr(cb, "admitted_covering_units", covering_units)
    out = tmp_path / "bundle"
    cb.build_certificate_bundle("482/2024", out, graph_store_root=tmp_path / "graph")
    blob = json.loads((out / "materialization/content_blobs.jsonl").read_text())
    assert blob["content_json"]["text"] == "Child text."
    assert "Parent original prose." not in json.dumps(blob)
    cb.verify_bundle(out)
    assert check_certificate_bundle(out).status is CertificateEnvelopeCheckStatus.VALID


def test_certificate_raw_predecessor_unavailable_does_not_block_coarse(monkeypatch, tmp_path) -> None:
    import lawvm.tools.certificate_bundle as cb

    body = _certificate_source_body(_certificate_source_node("section", "1", "lead", _certificate_source_node("subsection", "1", "child")))
    _install_certificate_source_inputs(monkeypatch, (body,))

    def retired(*_args, **_kwargs):
        raise AssertionError("certificate raw-selector predecessor reached")

    # The previous module-global raw selector can be unavailable; canonical
    # admission still legitimately calls the proposer in its owning module.
    monkeypatch.setattr(cb, "covering_units", retired, raising=False)
    out = tmp_path / "bundle"
    cb.build_certificate_bundle("482/2024", out, granularity="section", graph_store_root=tmp_path / "graph")
    cb.verify_bundle(out)
    assert check_certificate_bundle(out).status is CertificateEnvelopeCheckStatus.VALID


def test_certificate_supported_complete_artifacts_match_raw_predecessor(monkeypatch, tmp_path) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.core.stage_result import CoverageCertificate, StageResult
    from lawvm.substrate.transition_graph_replay import covering_units

    body = _certificate_source_body(_certificate_source_node("section", "1", "lead", _certificate_source_node("subsection", "1", "child")))
    calls = _install_certificate_source_inputs(monkeypatch, (body, body))
    # The real projection stages read process-lifetime legal-surface caches and
    # are not part of the admission relation under test. Freeze one identical
    # account for both builds so the comparison isolates admitted materialization.
    fixed_projection_stage = StageResult(
        value=None,
        coverage=CoverageCertificate(unit="fixed_projection", total=0),
    )
    monkeypatch.setattr(
        cb,
        "_fi_projection_stage",
        lambda _project_fn, _statute_id, _corpus: fixed_projection_stage,
    )
    original_admission = cb.admitted_covering_units
    admitted = []

    def counted_admission(tree, prefix, granularity):
        assert prefix == "" and granularity == "section"
        admitted.append(tree)
        return original_admission(tree, prefix, granularity)

    monkeypatch.setattr(cb, "admitted_covering_units", counted_admission)
    current = cb.build_certificate_bundle("482/2024", tmp_path / "current", granularity="section", graph_store_root=tmp_path / "current-graph")
    monkeypatch.setattr(cb, "admitted_covering_units", covering_units)
    legacy = cb.build_certificate_bundle("482/2024", tmp_path / "legacy", granularity="section", graph_store_root=tmp_path / "legacy-graph")
    assert _certificate_directory_bytes(tmp_path / "current") == _certificate_directory_bytes(tmp_path / "legacy")
    assert len(admitted) == 2 and all(tree is body for tree in admitted)
    assert current.roots == legacy.roots
    assert current.certificate_id == legacy.certificate_id
    assert current.build_id == legacy.build_id
    assert _certificate_directory_bytes(tmp_path / "current-graph") == _certificate_directory_bytes(tmp_path / "legacy-graph")
    assert calls == ["replay", "stage:2024-08-01", "materialize:2024-07-22", "materialize:2024-08-01", "seam-runtime"] * 2


def test_certificate_late_refusal_preserves_actual_previous_bundle_and_graph(monkeypatch, tmp_path) -> None:
    import lawvm.tools.certificate_bundle as cb
    from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError

    good = _certificate_source_body(_certificate_source_node("section", "1", "ordinary"))
    bad = _certificate_source_body(_certificate_source_node("section", "1", "lead", _certificate_source_node("subsection", "1", "child")))
    _install_certificate_source_inputs(monkeypatch, (good,))
    out, graph = tmp_path / "bundle", tmp_path / "graph"
    cb.build_certificate_bundle("482/2024", out, graph_store_root=graph)
    previous_bundle = _certificate_directory_bytes(out)
    previous_graph = _certificate_directory_bytes(graph)
    _install_certificate_source_inputs(monkeypatch, (good, bad))
    with pytest.raises(TransitionGraphProjectionError, match="covering_text_unrepresented"):
        cb.build_certificate_bundle("482/2024", out, graph_store_root=graph)
    assert _certificate_directory_bytes(out) == previous_bundle
    assert _certificate_directory_bytes(graph) == previous_graph
    cb.verify_bundle(out)
    assert check_certificate_bundle(out).status is CertificateEnvelopeCheckStatus.VALID
