"""Residual hygiene gates from Pro review 2026-08-22 (REGISTER / DOC / META-4 / liveness)."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from lawvm.core.evidence_policy import (
    check_presence_seed_bundle_coherence,
    registry_from_dict,
)
from lawvm.core.required_semantic_gates import (
    RequiredSemanticGateError,
    check_required_semantic_gates,
)
from scripts.inventory_frozen_carrier_successors import (
    load_replace_safe_register,
    scan_with_register,
    validate_replace_safe_register,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_PIN_MANIFEST_PATH = _REPO_ROOT / "tests" / "data" / "golden_semantic_state_root_pins.json"
_FI_POLICY_PATH = (
    _REPO_ROOT / "data" / "fi" / "v1" / "evidence_policy" / "lawvm.fi.v1.evidence_policy.v0.json"
)
_REGISTER_PATH = _REPO_ROOT / "tests" / "data" / "frozen_carrier_replace_safe_register.json"


def _git_head_short() -> str:
    return (
        subprocess.check_output(
            ("git", "rev-parse", "--short", "HEAD"),
            cwd=_REPO_ROOT,
            text=True,
        )
        .strip()
    )


def test_replace_safe_register_keys_resolve_and_are_unique() -> None:
    register = load_replace_safe_register(_REGISTER_PATH)
    records, _summary, _register = scan_with_register()
    by_key = {record.key: record for record in records}
    violations = validate_replace_safe_register(register, records_by_key=by_key)
    assert violations == [], "replace-safe register violations:\n  " + "\n  ".join(
        violations
    )


def test_current_state_header_matches_git_head() -> None:
    if not _CURRENT_STATE_PATH.exists():
        pytest.skip("notes_internal current-state file not present in this checkout")
    text = _CURRENT_STATE_PATH.read_text(encoding="utf-8")
    head = _git_head_short()
    match = re.search(r"HEAD \(observed\):\s+([0-9a-f]{7,40})", text)
    assert match is not None, "LAWVM_CURRENT_STATE.md missing HEAD (observed) line"
    observed = match.group(1)
    assert observed == head or head.startswith(observed) or observed.startswith(head), (
        f"CURRENT_STATE HEAD pin {observed!r} does not match git HEAD {head!r}"
    )


def test_live_fi_evidence_policy_registry_bundle_coherence() -> None:
    if not _FI_POLICY_PATH.exists():
        pytest.skip("shipped FI evidence policy file not present")
    registry = registry_from_dict(
        json.loads(_FI_POLICY_PATH.read_text(encoding="utf-8"))
    )
    registry.verify_hash()
    assert check_presence_seed_bundle_coherence(registry) is True


def test_golden_semantic_state_root_pin_manifest_matches_tests() -> None:
    if not _PIN_MANIFEST_PATH.exists():
        pytest.skip("golden semantic state-root pin manifest not present")
    manifest = json.loads(_PIN_MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest.get("schema_id") == "lawvm.golden_semantic_state_root_pins.v1"
    pins = manifest.get("pins")
    assert isinstance(pins, list) and pins
    for entry in pins:
        pin_id = entry["pin_id"]
        rel_path = entry["file"]
        expected = entry["digest"]
        account = entry.get("semantic_change_account", "")
        assert isinstance(account, str) and account.strip(), (
            f"{pin_id}: semantic_change_account required"
        )
        source = (_REPO_ROOT / rel_path).read_text(encoding="utf-8")
        assert expected in source, (
            f"{pin_id}: digest {expected!r} not found in {rel_path}; "
            "update pin + semantic_change_account together"
        )


def test_required_semantic_gate_wiring_retention_is_live() -> None:
    check_required_semantic_gates(_REPO_ROOT)


def test_required_semantic_gate_wiring_deletion_fails(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    for relative in (
        "scripts/ci_sharded.sh",
        "scripts/release_hygiene.sh",
        "notes/SEMANTIC_RELEASE_HYGIENE.md",
        "src/lawvm/core/required_semantic_gates.py",
    ):
        src = _REPO_ROOT / relative
        dst = work / relative
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    ci = work / "scripts" / "ci_sharded.sh"
    ci.write_text(
        ci.read_text(encoding="utf-8").replace(
            "./scripts/release_hygiene.sh --allow-dirty",
            "# release hygiene removed",
        ),
        encoding="utf-8",
    )
    with pytest.raises(RequiredSemanticGateError, match="ci_invokes_release_hygiene"):
        check_required_semantic_gates(work)


def test_replace_safe_register_stale_key_fails_validation() -> None:
    register = load_replace_safe_register(_REGISTER_PATH)
    stale_key = "lawvm.core.compile_facade:CompileFacade"
    assert stale_key not in register.replace_safe
    violations = validate_replace_safe_register(
        type(register)(
            replace_safe=register.replace_safe + (stale_key,),
            disposition_overrides=register.disposition_overrides,
            override_reasons=register.override_reasons,
            raw=register.raw,
        )
    )
    assert any("CompileFacade" in item for item in violations)
