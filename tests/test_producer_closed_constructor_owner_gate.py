"""§6.4 constructor-owner hard gate for a bounded producer-closed starter set.

Pro review  §6.4:
unauthorized production construction of producer-closed carriers is hard-zero.
Tests may keep exact fixtures under named ``test_fixture_exceptions``.

Also pins status↔issues coupling falsifiers for the two checker-result carriers
in the starter set (no VERIFIED-with-issues / MISMATCH-without-issues).

Evidence only — does not authorize replay.
"""

from pathlib import Path

import pytest

from lawvm.core.cnf_checker import (
    CNFIndependentCheckCode,
    CNFIndependentCheckError,
    CNFIndependentCheckIssue,
    CNFIndependentCheckResult,
    CNFIndependentCheckStatus,
)
from lawvm.core.public_claim_lifecycle import PublicClaimLifecycleEvent
from lawvm.core.semantic_stream_store import SemanticStreamEvent
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckCode,
    SourceAccountCheckIssue,
    SourceAccountCheckerError,
    SourceAccountCheckResult,
    SourceAccountCheckStatus,
)
from scripts.inventory_producer_closed_constructors import (
    REGISTER_PATH,
    evaluate_gate,
    load_register,
    scan_repo,
    scan_source_for_sites,
    unauthorized_sites,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_STARTER_TYPES: tuple[type, ...] = (
    SemanticStreamEvent,
    PublicClaimLifecycleEvent,
    CNFIndependentCheckResult,
    SourceAccountCheckResult,
)
_FORBIDDEN_PATCH_NAMES = frozenset(
    {"with_fields", "with_status", "copy_with", "evolve", "patch"}
)
_STARTER_NAMES = frozenset(
    {
        "SemanticStreamEvent",
        "PublicClaimLifecycleEvent",
        "CNFIndependentCheckResult",
        "SourceAccountCheckResult",
    }
)


def _root(label: str) -> str:
    digest = "".join(f"{ord(ch):02x}" for ch in label)[:64].ljust(64, "0")
    return f"sha256:{digest}"


class TestProducerClosedConstructorOwnerGate:
    def test_register_exists_and_matches_schema(self) -> None:
        assert REGISTER_PATH.is_file()
        reg = load_register()
        assert reg.schema_id == "lawvm.producer_closed_constructor_owners"
        assert reg.policy == "default_deny_outside_owner"
        assert {c.class_name for c in reg.carriers} == _STARTER_NAMES

    def test_no_parse_failures(self) -> None:
        result = evaluate_gate(repo_root=_REPO_ROOT)
        assert result["failures"] == [], result["failures"]

    def test_production_construction_hard_zero_outside_owners(self) -> None:
        result = evaluate_gate(repo_root=_REPO_ROOT)
        if result["unauthorized"]:
            lines = [
                f"  {row['path']}:{row['line']} {row['carrier']} ({row['canonical']})"
                for row in result["unauthorized"]
            ]
            pytest.fail(
                "\n[§6.4] unauthorized producer-closed constructor call(s):\n"
                + "\n".join(lines)
                + "\n\nMove construction into the owner module, or — tests only — "
                "register an exact path in "
                "tests/data/producer_closed_constructor_owners.json "
                "test_fixture_exceptions.\n"
            )

    def test_owner_sites_exist_for_each_starter_carrier(self) -> None:
        """Guard-liveness: the gate sees real owner construction, not an empty scan."""

        sites, failures = scan_repo(_REPO_ROOT)
        assert failures == [], failures
        owned = {site.carrier for site in sites if site.disposition == "owner"}
        assert owned == _STARTER_NAMES
        assert sum(1 for site in sites if site.disposition == "owner") >= 4

    def test_falsifier_detects_unauthorized_production_construction(self) -> None:
        reg = load_register()
        src = '''\
from lawvm.core.cnf_checker import CNFIndependentCheckResult, CNFIndependentCheckStatus

def forge() -> CNFIndependentCheckResult:
    return CNFIndependentCheckResult(
        status=CNFIndependentCheckStatus.VERIFIED,
        issues=(),
        expected_universe_root="sha256:" + ("a" * 64),
        actual_universe_root="sha256:" + ("b" * 64),
        expected_account_root="sha256:" + ("c" * 64),
        actual_account_root="sha256:" + ("d" * 64),
        expected_cnf_root=None,
        actual_cnf_root=None,
    )
'''
        sites = scan_source_for_sites(
            src,
            rel_path="src/lawvm/core/forged_consumer.py",
            register=reg,
        )
        bad = unauthorized_sites(sites)
        assert len(bad) == 1
        assert bad[0].carrier == "CNFIndependentCheckResult"
        assert bad[0].disposition == "unauthorized"

    def test_falsifier_allows_named_test_exception_path(self) -> None:
        reg = load_register()
        src = "x = SourceAccountCheckResult()\n"
        sites = scan_source_for_sites(
            src,
            rel_path="tests/test_cnf_checker.py",
            register=reg,
        )
        assert sites
        assert all(site.disposition == "test_exception" for site in sites)

    def test_starter_carriers_refuse_legacy_generic_patch_aliases(self) -> None:
        for cls in _STARTER_TYPES:
            for name in _FORBIDDEN_PATCH_NAMES:
                assert name not in vars(cls), f"{cls.__name__}.{name}"
                assert not hasattr(cls, name), f"{cls.__name__}.{name}"


class TestCheckerResultStatusIssuesCoupling:
    def test_cnf_verified_with_issues_fails_loud(self) -> None:
        issue = CNFIndependentCheckIssue(
            code=CNFIndependentCheckCode.INPUT_TYPE,
            subject="projection",
            detail="forged issue under verified status",
        )
        with pytest.raises(CNFIndependentCheckError, match="forbids issues"):
            CNFIndependentCheckResult(
                status=CNFIndependentCheckStatus.VERIFIED,
                issues=(issue,),
                expected_universe_root=_root("eu"),
                actual_universe_root=_root("au"),
                expected_account_root=_root("ea"),
                actual_account_root=_root("aa"),
                expected_cnf_root=None,
                actual_cnf_root=None,
            )

    def test_cnf_mismatch_without_issues_fails_loud(self) -> None:
        with pytest.raises(CNFIndependentCheckError, match="requires at least one"):
            CNFIndependentCheckResult(
                status=CNFIndependentCheckStatus.MISMATCH,
                issues=(),
                expected_universe_root=_root("eu"),
                actual_universe_root=_root("au"),
                expected_account_root=_root("ea"),
                actual_account_root=_root("aa"),
                expected_cnf_root=None,
                actual_cnf_root=None,
            )

    def test_cnf_blocked_without_issues_ok(self) -> None:
        result = CNFIndependentCheckResult(
            status=CNFIndependentCheckStatus.BLOCKED,
            issues=(),
            expected_universe_root=_root("eu"),
            actual_universe_root=_root("au"),
            expected_account_root=_root("ea"),
            actual_account_root=_root("aa"),
            expected_cnf_root=None,
            actual_cnf_root=None,
        )
        assert result.status is CNFIndependentCheckStatus.BLOCKED
        assert result.issues == ()

    def test_source_account_verified_with_issues_fails_loud(self) -> None:
        issue = SourceAccountCheckIssue(
            SourceAccountCheckCode.INPUT_TYPE,
            "account",
            "forged issue under verified status",
        )
        with pytest.raises(SourceAccountCheckerError, match="forbids issues"):
            SourceAccountCheckResult(
                status=SourceAccountCheckStatus.VERIFIED,
                issues=(issue,),
                actual_head=None,
                expected_universe_root=None,
                actual_universe_root=None,
            )

    def test_source_account_mismatch_without_issues_fails_loud(self) -> None:
        with pytest.raises(SourceAccountCheckerError, match="requires at least one"):
            SourceAccountCheckResult(
                status=SourceAccountCheckStatus.MISMATCH,
                issues=(),
                actual_head=None,
                expected_universe_root=None,
                actual_universe_root=None,
            )
