"""Falsifiers for distribution manifest + required semantic-gate retention."""

import json
from pathlib import Path

import pytest

from lawvm.core.distribution_manifest import (
    SCHEMA_DISTRIBUTION_MANIFEST,
    DistributionManifest,
    DistributionManifestError,
    ExternalServiceRecord,
    LicenseEntry,
    PrivacyClassification,
    ProvenanceEntry,
    PublicationScope,
    check_distribution_manifest,
    check_repo_distribution_manifest,
    distribution_manifest_from_mapping,
    load_repo_distribution_manifest,
)
from lawvm.core.required_semantic_gates import (
    REQUIRED_SEMANTIC_GATES,
    RequiredSemanticGateError,
    check_required_semantic_gates,
    required_semantic_gate_ids,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _sample_manifest(**overrides: object) -> DistributionManifest:
    raw: dict[str, object] = {
        "schema": SCHEMA_DISTRIBUTION_MANIFEST,
        "subject_binding": "repo:lawvm:test-subject",
        "licenses": [
            {
                "component_id": "code",
                "spdx_expression": "MIT",
                "applies_to": "source",
                "redistribution_notes": "see LICENSE",
            }
        ],
        "provenance": [
            {
                "entry_id": "lock",
                "kind": "dependency_provenance",
                "description": "uv.lock pins dependencies",
                "locator": "uv.lock",
            }
        ],
        "privacy_classification": PrivacyClassification.PUBLIC.value,
        "privacy_notes": "public tree only",
        "external_services": [
            {
                "service_id": "none-required",
                "purpose": "deterministic core needs no external API",
                "data_leaving_boundary": "none",
                "required_for_deterministic_core": False,
            }
        ],
        "permitted_publication_scope": PublicationScope.RESEARCH_PREVIEW_PACKAGE.value,
        "publication_constraints": [
            "Do not ship local corpora",
        ],
    }
    raw.update(overrides)
    return distribution_manifest_from_mapping(raw)


def test_repo_distribution_manifest_loads_and_gates() -> None:
    manifest = check_repo_distribution_manifest(_REPO_ROOT)
    assert manifest.schema == SCHEMA_DISTRIBUTION_MANIFEST
    assert manifest.privacy_classification is PrivacyClassification.PUBLIC
    assert (
        manifest.permitted_publication_scope
        is PublicationScope.RESEARCH_PREVIEW_PACKAGE
    )
    assert manifest.licenses
    assert manifest.provenance
    assert DistributionManifest.authorizes_mutation is False
    assert DistributionManifest.replay_authorized is False
    assert DistributionManifest.grants_execution_permit is False
    check_distribution_manifest(manifest)


def test_omit_licenses_blocks_manifest() -> None:
    with pytest.raises(DistributionManifestError, match="licenses must be non-empty"):
        DistributionManifest(
            subject_binding="repo:x",
            licenses=(),
            provenance=(
                ProvenanceEntry(
                    entry_id="a",
                    kind="dependency_provenance",
                    description="x",
                ),
            ),
            privacy_classification=PrivacyClassification.PUBLIC,
            privacy_notes="n",
            external_services=(),
            permitted_publication_scope=PublicationScope.PUBLIC_SOURCE_TREE,
            publication_constraints=(),
        )


def test_unknown_privacy_blocks_distribution_claim() -> None:
    with pytest.raises(DistributionManifestError, match="UNKNOWN_BLOCKING"):
        _sample_manifest(
            privacy_classification=PrivacyClassification.UNKNOWN_BLOCKING.value
        )


def test_not_declared_publication_scope_blocks() -> None:
    with pytest.raises(DistributionManifestError, match="NOT_DECLARED"):
        _sample_manifest(
            permitted_publication_scope=PublicationScope.NOT_DECLARED.value
        )


def test_unsorted_licenses_are_rejected() -> None:
    with pytest.raises(DistributionManifestError, match="sorted by component_id"):
        _sample_manifest(
            licenses=[
                {
                    "component_id": "z-last",
                    "spdx_expression": "MIT",
                    "applies_to": "a",
                    "redistribution_notes": "n",
                },
                {
                    "component_id": "a-first",
                    "spdx_expression": "MIT",
                    "applies_to": "a",
                    "redistribution_notes": "n",
                },
            ]
        )


def test_manifest_root_stable_for_same_body() -> None:
    left = _sample_manifest()
    right = _sample_manifest()
    assert left.manifest_root == right.manifest_root
    assert left.manifest_root.startswith("sha256:")


def test_required_semantic_gates_pass_on_repo() -> None:
    check_required_semantic_gates(_REPO_ROOT)
    ids = required_semantic_gate_ids()
    assert "ci_invokes_release_hygiene" in ids
    assert "release_hygiene_distribution_manifest_stage" in ids
    assert "branch_protection_policy_documented" in ids
    assert len(ids) == len(REQUIRED_SEMANTIC_GATES)


def test_deleting_release_hygiene_invocation_fails_gate(
    tmp_path: Path,
) -> None:
    """Strongest item-7 falsifier: sever CI wiring and the gate must turn red."""
    work = tmp_path / "repo"
    _clone_gate_owners(work)
    ci = work / "scripts" / "ci_sharded.sh"
    ci.write_text(
        ci.read_text(encoding="utf-8").replace(
            "./scripts/release_hygiene.sh --allow-dirty",
            "# severed release hygiene invocation",
        ),
        encoding="utf-8",
    )
    with pytest.raises(RequiredSemanticGateError, match="ci_invokes_release_hygiene"):
        check_required_semantic_gates(work)


def test_deleting_distribution_stage_fails_gate(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    _clone_gate_owners(work)
    script = work / "scripts" / "release_hygiene.sh"
    script.write_text(
        script.read_text(encoding="utf-8").replace(
            'run_stage 7 "distribution manifest and required semantic gates" '
            "stage_distribution_and_gates",
            "# severed distribution stage",
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        RequiredSemanticGateError,
        match="release_hygiene_distribution_manifest_stage",
    ):
        check_required_semantic_gates(work)


def test_deleting_committed_manifest_fails_gate(tmp_path: Path) -> None:
    work = tmp_path / "repo"
    _clone_gate_owners(work)
    (work / "docs" / "distribution_manifest.json").unlink()
    with pytest.raises(
        RequiredSemanticGateError, match="distribution_manifest_committed"
    ):
        check_required_semantic_gates(work)


def test_repo_manifest_json_round_trip_fields() -> None:
    path = _REPO_ROOT / "docs" / "distribution_manifest.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    manifest = load_repo_distribution_manifest(_REPO_ROOT)
    assert raw["schema"] == manifest.schema
    assert {row["component_id"] for row in raw["licenses"]} == {
        row.component_id for row in manifest.licenses
    }
    assert all(isinstance(row, LicenseEntry) for row in manifest.licenses)
    assert all(isinstance(row, ProvenanceEntry) for row in manifest.provenance)
    assert all(
        isinstance(row, ExternalServiceRecord) for row in manifest.external_services
    )


def _clone_gate_owners(work: Path) -> None:
    """Copy only the files required_semantic_gates inspects."""
    for gate in REQUIRED_SEMANTIC_GATES:
        src = _REPO_ROOT / gate.owner_relative_path
        dest = work / gate.owner_relative_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")


def test_release_gate_entrypoint_runs_both_checks(capsys: pytest.CaptureFixture[str]) -> None:
    """The maintained entrypoint executes BOTH release checks on the repo."""
    from lawvm.tools.release_gates import main

    assert main() == 0
    out = capsys.readouterr().out
    assert "PASS: distribution manifest" in out
    assert "PASS: required semantic gates retained" in out


def test_release_gate_entrypoint_is_declared_and_stage_7_invokes_it() -> None:
    """Full-path wiring: [project.scripts] declares the owner and release
    hygiene stage 7 invokes exactly that entrypoint, so the inventory
    scanner sees the maintained operational consumer and the deterministic
    gate reaches both checks."""
    import tomllib

    pyproject = tomllib.loads(
        (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    scripts = pyproject["project"]["scripts"]
    assert scripts["lawvm-release-gates"] == "lawvm.tools.release_gates:main"

    hygiene = (_REPO_ROOT / "scripts" / "release_hygiene.sh").read_text(
        encoding="utf-8"
    )
    assert (
        'run_stage 7 "distribution manifest and required semantic gates" '
        "stage_distribution_and_gates" in hygiene
    )
    assert "uv run lawvm-release-gates" in hygiene
