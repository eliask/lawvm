"""Focused tests for the navigation-only review delta index."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts.review_delta import HARD_NONCLAIMS, ReviewDeltaError, build_bundle, write_bundle


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _fixture_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "lawvm@example.invalid")
    _git(repo, "config", "user.name", "LawVM test")
    (repo / "src").mkdir()
    (repo / "notes").mkdir()
    (repo / "src" / "changed.py").write_text("BASE = 1\n", encoding="utf-8")
    (repo / "src" / "kept.py").write_text("KEPT = 1\n", encoding="utf-8")
    (repo / "notes" / "spec.md").write_text("# Governing spec\n", encoding="utf-8")
    old_command = "uv run pytest tests/test_old.py -q"
    prior_review = "\n".join(
        [
            "# Prior implementation review",
            "",
            "Owner: Ada Reviewer",
            "Falsifier: changed-source-check",
            "",
            "## Findings",
            "",
            "- F-1: inspect src/changed.py:1",
            "- src/kept.py:1",
            "- src/missing.py:4",
            "",
            "## Verdict",
            "",
            "ACCEPT — no changes required.",
            f"Command: {old_command}",
            "",
        ]
    )
    (repo / "notes" / "prior.md").write_text(prior_review, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base fixture")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "changed.py").write_text("BASE = 2\n", encoding="utf-8")
    _git(repo, "add", "src/changed.py")
    _git(repo, "commit", "-qm", "change fixture")
    head = _git(repo, "rev-parse", "HEAD")
    return repo, base, head


def _read_manifest(output: Path) -> dict[str, Any]:
    return json.loads((output / "evidence_manifest.json").read_text(encoding="utf-8"))


def _evidence_by_path(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    evidence = manifest["evidence"]
    assert isinstance(evidence, list)
    rows = [row for row in evidence if isinstance(row, dict) and "path" in row]
    return {str(row["path"]): row for row in rows}


def test_changed_paths_and_prior_citations_become_stale_candidates(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    output = tmp_path / "bundle"

    bundle = build_bundle(
        repo=repo,
        base=base,
        head=head,
        spec="notes/spec.md",
        prior_review="notes/prior.md",
    )
    write_bundle(bundle, output)

    changed_paths = (output / "changed_paths.txt").read_text(encoding="utf-8")
    assert "M\tsrc/changed.py" in changed_paths
    assert "src/kept.py" not in changed_paths

    manifest = _read_manifest(output)
    by_path = _evidence_by_path(manifest)
    path_hashes = manifest["path_hashes"]
    assert {row["path"] for row in path_hashes} == {"src/changed.py"}
    assert path_hashes[0]["base_sha256"] != path_hashes[0]["head_sha256"]
    assert by_path["src/changed.py"]["label"] == "stale_source"
    assert by_path["src/kept.py"]["label"] == "not_rerun"
    assert by_path["src/missing.py"]["label"] == "not_rerun"

    stale = (output / "stale_evidence.txt").read_text(encoding="utf-8")
    assert "stale_source\tstale_source\tsrc/changed.py" in stale
    assert "missing_prior_path\tnot_rerun\tsrc/missing.py" in stale
    assert "ACCEPT" not in (output / "review_index.md").read_text(encoding="utf-8")
    assert "ACCEPT" not in (output / "evidence_manifest.json").read_text(encoding="utf-8")
    review_index = (output / "review_index.md").read_text(encoding="utf-8")
    assert "Ada Reviewer" in review_index
    assert "PRIOR FINDINGS (not authoritative for this pass)" in review_index


def test_matching_hash_is_byte_identity_not_reuse(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    kept_hash = hashlib.sha256((repo / "src" / "kept.py").read_bytes()).hexdigest()
    prior = repo / "notes" / "prior.md"
    prior.write_text(
        prior.read_text(encoding="utf-8").replace(
            "- src/kept.py:1",
            f"- src/kept.py:1 sha256:{kept_hash}",
        ),
        encoding="utf-8",
    )
    output = tmp_path / "bundle"
    write_bundle(
        build_bundle(
            repo=repo,
            base=base,
            head=head,
            spec="notes/spec.md",
            prior_review="notes/prior.md",
        ),
        output,
    )

    manifest_text = (output / "evidence_manifest.json").read_text(encoding="utf-8")
    manifest = _read_manifest(output)
    assert _evidence_by_path(manifest)["src/kept.py"]["label"] == "byte_identical_artifact"
    assert "byte identity does not establish semantic validity" in manifest_text
    assert "same_inputs" not in manifest_text


def test_missing_prior_review_is_explicit(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    output = tmp_path / "bundle"
    write_bundle(
        build_bundle(
            repo=repo,
            base=base,
            head=head,
            spec="notes/spec.md",
            prior_review="notes/no-such-review.md",
        ),
        output,
    )

    manifest = _read_manifest(output)
    assert "prior review file is missing" in " ".join(str(item) for item in manifest["diagnostics"])
    stale = (output / "stale_evidence.txt").read_text(encoding="utf-8")
    assert "missing_prior_review" in stale
    assert "notes/no-such-review.md" in stale
    assert "no-such-review.md" in (output / "review_index.md").read_text(encoding="utf-8")


def test_run_command_change_is_stale_command(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    run_dir = repo / ".tmp" / "agent_runs" / "one"
    run_dir.mkdir(parents=True)
    (run_dir / "command.txt").write_text("uv run pytest tests/test_new.py -q\n", encoding="utf-8")
    output = tmp_path / "bundle"
    write_bundle(
        build_bundle(
            repo=repo,
            base=base,
            head=head,
            spec="notes/spec.md",
            prior_review="notes/prior.md",
            run_dir=run_dir,
        ),
        output,
    )

    manifest = _read_manifest(output)
    command_rows = [row for row in manifest["evidence"] if row.get("path") == ".tmp/agent_runs/one/command.txt"]
    assert command_rows and command_rows[0]["label"] == "stale_command"
    assert "stale_command" in (output / "stale_evidence.txt").read_text(encoding="utf-8")


def test_every_output_has_the_hard_nonclaim_header(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    output = tmp_path / "bundle"
    write_bundle(
        build_bundle(
            repo=repo,
            base=base,
            head=head,
            spec="notes/spec.md",
            prior_review="notes/prior.md",
        ),
        output,
    )

    for artifact in ("review_index.md", "evidence_manifest.json", "changed_paths.txt", "stale_evidence.txt"):
        content = (output / artifact).read_text(encoding="utf-8")
        assert all(nonclaim in content for nonclaim in HARD_NONCLAIMS)
    manifest = _read_manifest(output)
    labels = {str(row["label"]) for row in manifest["evidence"]}
    assert labels <= {
        "not_rerun",
        "new",
        "stale_source",
        "stale_command",
        "inputs_changed_unknown",
        "byte_identical_artifact",
    }


def test_expect_head_refuses_dirty_worktree(tmp_path: Path) -> None:
    repo, base, head = _fixture_repo(tmp_path)
    (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(ReviewDeltaError, match="dirty worktree"):
        build_bundle(
            repo=repo,
            base=base,
            head=head,
            spec="notes/spec.md",
            prior_review="notes/prior.md",
            expect_head=head,
        )
