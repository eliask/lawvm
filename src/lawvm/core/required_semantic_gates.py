"""Required semantic-gate retention.

System-level DoD: *No mandatory gate can be removed while repository checks
remain green.*  Host-side branch protection (GitHub/GitLab rulesets) is an
external ops control and is **not** simulated by in-repo YAML that pretends to
be GitHub settings.  The in-repo owner is this inventory plus
``scripts/release_hygiene.sh`` / ``scripts/ci_sharded.sh`` wiring: each
mandatory semantic check is enumerated with exact file needles so deleting the
wiring turns a deterministic gate red.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final


class RequiredSemanticGateError(ValueError):
    """A mandatory semantic gate is missing or severed from its owner file."""


@dataclass(frozen=True, slots=True, match_args=False)
class RequiredSemanticGate:
    """One mandatory gate that must remain wired while CI stays green."""

    gate_id: str
    owner_relative_path: str
    required_substrings: tuple[str, ...]
    rationale: str


# Inventory is closed and ordered.  Adding a gate is an explicit change;
# removing one without retiring this row must fail check_required_semantic_gates.
REQUIRED_SEMANTIC_GATES: Final[tuple[RequiredSemanticGate, ...]] = (
    RequiredSemanticGate(
        gate_id="ci_invokes_release_hygiene",
        owner_relative_path="scripts/ci_sharded.sh",
        required_substrings=(
            "./scripts/release_hygiene.sh --allow-dirty",
            "=== [6/6] release hygiene ===",
        ),
        rationale=(
            "Full bounded CI must invoke deterministic release hygiene; dropping "
            "the call would leave repository checks green without the release gate."
        ),
    ),
    RequiredSemanticGate(
        gate_id="release_hygiene_distribution_manifest_stage",
        owner_relative_path="scripts/release_hygiene.sh",
        required_substrings=(
            'run_stage 7 "distribution manifest and required semantic gates" '
            "stage_distribution_and_gates",
            "stage_distribution_and_gates() (",
            "scripts/check_distribution_release_gates.py",
        ),
        rationale=(
            "Release hygiene must validate the distribution/licensing/privacy "
            "manifest and the required-semantic-gates inventory."
        ),
    ),
    RequiredSemanticGate(
        gate_id="release_hygiene_semantic_review_boundary",
        owner_relative_path="scripts/release_hygiene.sh",
        required_substrings=(
            "notes/SEMANTIC_RELEASE_HYGIENE.md",
            "Semantic review remains required",
        ),
        rationale=(
            "Deterministic release hygiene must keep the explicit boundary that "
            "green mechanical stages are not semantic-review clearance."
        ),
    ),
    RequiredSemanticGate(
        gate_id="semantic_release_hygiene_spec_present",
        owner_relative_path="notes/SEMANTIC_RELEASE_HYGIENE.md",
        required_substrings=(
            "Deterministic checks versus semantic judgment",
            "scripts/release_hygiene.sh",
        ),
        rationale=(
            "The normative semantic-release contract must remain present as the "
            "reviewer-owned gate companion to deterministic release hygiene."
        ),
    ),
    RequiredSemanticGate(
        gate_id="branch_protection_policy_documented",
        owner_relative_path="docs/security-privacy.md",
        required_substrings=(
            "Protected branch and required semantic gates",
            "Host branch protection",
            "required semantic gates",
        ),
        rationale=(
            "Branch protection is a host-side control; the public security note "
            "must keep the in-repo mandatory-gate inventory discoverable."
        ),
    ),
    RequiredSemanticGate(
        gate_id="distribution_manifest_committed",
        owner_relative_path="docs/distribution_manifest.json",
        required_substrings=(
            "lawvm.distribution.manifest.internal.v0",
            "privacy_classification",
            "permitted_publication_scope",
            "external_services",
        ),
        rationale=(
            "The committed distribution/licensing/privacy manifest must remain "
            "in the public tree for release accounting."
        ),
    ),
)


def check_required_semantic_gates(repo_root: Path | None = None) -> None:
    """Fail if any mandatory semantic gate needle is missing from its owner file."""
    root = repo_root if repo_root is not None else Path.cwd()
    missing: list[str] = []
    for gate in REQUIRED_SEMANTIC_GATES:
        path = root / gate.owner_relative_path
        if not path.is_file():
            missing.append(
                f"{gate.gate_id}: missing owner file {gate.owner_relative_path}"
            )
            continue
        text = path.read_text(encoding="utf-8")
        for needle in gate.required_substrings:
            if needle not in text:
                missing.append(
                    f"{gate.gate_id}: missing required substring in "
                    f"{gate.owner_relative_path}: {needle!r}"
                )
    if missing:
        raise RequiredSemanticGateError(
            "mandatory semantic gate(s) severed while checks would otherwise stay "
            "green:\n" + "\n".join(f"  - {row}" for row in missing)
        )


def required_semantic_gate_ids() -> tuple[str, ...]:
    """Stable ordered gate ids for tests and inventories."""
    return tuple(gate.gate_id for gate in REQUIRED_SEMANTIC_GATES)
