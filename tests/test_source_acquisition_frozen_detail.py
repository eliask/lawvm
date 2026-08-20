"""deep-ownership FrozenDict falsifiers for source-acquisition detail maps."""

from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.source_acquisition import (
    SourceAcquisitionAssertion,
    SourceAcquisitionAttestation,
    SourceBundleAdmission,
    SourceBundlePolicy,
)


def test_source_acquisition_detail_defaults_are_frozen_dicts() -> None:
    assertion = SourceAcquisitionAssertion(
        assertion_id="assertion-default",
        jurisdiction="fi",
        artifact_id="2024/1",
        source_lane="official_xml",
        assertion_kind="source_artifact_available",
        acquisition_status="observed",
    )
    attestation = SourceAcquisitionAttestation(
        attestation_id="attestation-default",
        assertion_id="assertion-default",
        attestation_kind="artifact_digest_verified",
        producer_id="lawvm-test",
        attestation_status="verified",
    )
    admission = SourceBundleAdmission(
        assertion_id="assertion-default",
        admitted=False,
        admission_status="source_lane_blocked",
        policy_id="fi.source_bundle.v1",
        source_lane="official_xml",
    )
    policy = SourceBundlePolicy(
        policy_id="fi.source_bundle.v1",
        jurisdiction="fi",
        admitted_source_lanes=("official_xml",),
    )
    assert type(assertion.detail) is FrozenDict
    assert assertion.detail == FrozenDict()
    assert type(attestation.detail) is FrozenDict
    assert attestation.detail == FrozenDict()
    assert type(admission.detail) is FrozenDict
    assert admission.detail == FrozenDict()
    assert type(policy.detail) is FrozenDict
    assert policy.detail == FrozenDict()


def test_source_acquisition_detail_survives_caller_and_nested_mutation() -> None:
    caller_owned: dict[str, object] = {
        "witness": "source",
        "labels": ["a", "b"],
    }
    assertion = SourceAcquisitionAssertion(
        assertion_id="assertion-freeze",
        jurisdiction="fi",
        artifact_id="2024/1",
        source_lane="official_xml",
        assertion_kind="source_artifact_available",
        acquisition_status="observed",
        detail=cast(Any, caller_owned),
    )
    expected = assertion.detail
    caller_owned["extra"] = "injected"
    caller_owned["labels"] = ["mutated"]
    assert assertion.detail == expected
    assert assertion.detail["labels"] == ("a", "b")
    assert isinstance(assertion.detail, FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, assertion.detail)["witness"] = "mutated"

    attestation_caller: dict[str, object] = {"tags": ["verified"]}
    attestation = SourceAcquisitionAttestation(
        attestation_id="attestation-freeze",
        assertion_id="assertion-freeze",
        attestation_kind="artifact_digest_verified",
        producer_id="lawvm-test",
        attestation_status="verified",
        detail=cast(Any, attestation_caller),
    )
    attestation_expected = attestation.detail
    attestation_caller["tags"] = ["mutated"]
    assert attestation.detail == attestation_expected
    assert attestation.detail["tags"] == ("verified",)

    admission_caller: dict[str, object] = {"rows": [{"k": "v"}]}
    admission = SourceBundleAdmission(
        assertion_id="assertion-freeze",
        admitted=False,
        admission_status="source_lane_blocked",
        policy_id="fi.source_bundle.v1",
        source_lane="official_xml",
        detail=cast(Any, admission_caller),
    )
    admission_expected = admission.detail
    admission_caller["rows"] = [{"k": "mutated"}]
    assert admission.detail == admission_expected
    assert admission.detail["rows"] == (FrozenDict({"k": "v"}),)

    policy_caller: dict[str, object] = {"note": "policy", "tags": ["lane"]}
    policy = SourceBundlePolicy(
        policy_id="fi.source_bundle.v1",
        jurisdiction="fi",
        admitted_source_lanes=("official_xml",),
        detail=cast(Any, policy_caller),
    )
    policy_expected = policy.detail
    policy_caller["extra"] = "injected"
    policy_caller["tags"] = ["mutated"]
    assert policy.detail == policy_expected
    assert policy.detail["tags"] == ("lane",)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, policy.detail)["note"] = "mutated"
