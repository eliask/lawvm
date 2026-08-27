"""Distribution-manifest and required-semantic-gate release checks.

The maintained release-gate owner: declared in ``[project.scripts]`` as
``lawvm-release-gates`` and invoked by ``scripts/release_hygiene.sh``
stage 7.  Fails loud if the committed distribution/licensing/privacy
manifest is invalid or if a mandatory semantic-gate needle has been
deleted from its owner file.
"""

from pathlib import Path

from lawvm.core.distribution_manifest import check_repo_distribution_manifest
from lawvm.core.required_semantic_gates import (
    check_required_semantic_gates,
    required_semantic_gate_ids,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]


def main() -> int:
    manifest = check_repo_distribution_manifest(_REPO_ROOT)
    check_required_semantic_gates(_REPO_ROOT)
    gate_ids = ", ".join(required_semantic_gate_ids())
    print(
        "PASS: distribution manifest "
        f"(root={manifest.manifest_root}; "
        f"scope={manifest.permitted_publication_scope.value}; "
        f"privacy={manifest.privacy_classification.value})"
    )
    print(f"PASS: required semantic gates retained ({gate_ids})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
