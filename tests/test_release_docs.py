import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from pathlib import Path

_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
_DEVELOPER_LOCAL_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9._~-])/(?:home|Users)/(?:[^\s/'\"<>]+)"
)


def test_tracked_markdown_local_file_links_resolve() -> None:
    broken: list[str] = []
    for path in _tracked_markdown_files():
        text = path.read_text(encoding="utf-8")
        for match in _MARKDOWN_LINK_RE.finditer(text):
            target = match.group(1).split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            target_path = Path(target)
            if target_path.is_absolute():
                broken.append(f"{path}: absolute local link {target}")
                continue
            if not (path.parent / target_path).exists():
                broken.append(f"{path}: missing local link {target}")
    assert broken == []


def test_release_docs_do_not_expose_developer_local_paths() -> None:
    offenders: list[str] = []
    for path in _tracked_markdown_files():
        text = path.read_text(encoding="utf-8")
        if _DEVELOPER_LOCAL_PATH_RE.search(text):
            offenders.append(str(path))
    assert offenders == []


def test_release_scripts_have_valid_shell_syntax() -> None:
    subprocess.run(("bash", "-n", "scripts/ci.sh"), check=True)
    subprocess.run(("bash", "-n", "scripts/ci_sharded.sh"), check=True)
    subprocess.run(("bash", "-n", "scripts/test_shard.sh"), check=True)
    subprocess.run(("bash", "-n", "scripts/release_hygiene.sh"), check=True)
    subprocess.run(("bash", "-n", "scripts/build_release_archive.sh"), check=True)
    subprocess.run(("bash", "-n", "scripts/verify_release_archive.sh"), check=True)
    subprocess.run(("bash", "-n", "scripts/validate_ingest.sh"), check=True)


def test_canonical_ci_validates_pytest_shard_ownership() -> None:
    canonical = Path("scripts/ci.sh").read_text(encoding="utf-8")
    sharded = Path("scripts/ci_sharded.sh").read_text(encoding="utf-8")

    assert 'exec ./scripts/ci_sharded.sh "$@"' in canonical
    assert "./scripts/test_shard.sh validate" in sharded
    # test_shard.py is statically checked via the ``scripts/`` glob (#225
    # replaced the per-script allowlist with the directory).
    assert "\n    scripts/\n" in sharded
    assert "FAIL: pytest shard ownership is invalid." in sharded


def test_sharded_ci_supports_affected_path_selection() -> None:
    script = Path("scripts/ci_sharded.sh").read_text(encoding="utf-8")

    assert "--affected" in script
    assert "./scripts/test_shard.sh affected" in script
    assert "LAWVM_CI_AFFECTED_PATHS" in script
    assert "PYTEST_SELECTORS" in script
    assert 'run "$shard" -- "${PYTEST_SELECTORS[@]}"' in script
    assert "fail-fast AST ratchets" in script
    assert "fail-fast inventory ratchets" in script
    assert "fail-fast-files" in script
    assert "order-execution" in script
    ast_at = script.index("fail-fast AST ratchets")
    py001_at = script.index("=== [4b/6] whole-graph PY-001 (PEP 563 curtain) ===")
    inventory_at = script.index("fail-fast inventory ratchets")
    ty_at = script.index("=== [2/6] ty check ===")
    ruff_at = script.index("=== [1/6] ruff check ===")
    assert ruff_at < ast_at < py001_at < inventory_at < ty_at


def test_sharded_ci_keeps_durable_timing_records_for_failed_runs() -> None:
    script = Path("scripts/ci_sharded.sh").read_text(encoding="utf-8")

    run_id_jsonl = ".tmp/ci-shard-timings/${LAWVM_CI_TIMING_RUN_ID}.jsonl"
    latest_jsonl = ".tmp/ci-shard-timings/latest.jsonl"
    assert run_id_jsonl in script
    assert latest_jsonl in script

    latest_truncate_at = script.index(': > "$TIMING_LATEST_JSONL"')
    ruff_at = script.index("=== [1/6] ruff check ===")
    green_at = script.rindex('echo "=== SHARDED CI GREEN ==="')
    trap_at = script.index("trap 'append_ci_timing_history' EXIT")
    history_append_at = script.index(
        'cat "$TIMING_JSONL" >> "$TIMING_HISTORY_JSONL"'
    )
    append_def_at = script.index("append_ci_timing_history()")

    assert latest_truncate_at < ruff_at
    assert trap_at < ruff_at < green_at
    assert append_def_at < trap_at
    assert history_append_at < green_at
    assert "TIMING_HISTORY_APPENDED" in script
    assert "append_ci_timing_history" in script[green_at:]
    assert script.count('cat "$TIMING_JSONL" >> "$TIMING_HISTORY_JSONL"') == 1


def test_release_archive_script_emits_verification_sidecars() -> None:
    script = Path("scripts/build_release_archive.sh").read_text(encoding="utf-8")
    assert 'sha256sum "$out"' in script
    assert '>"${out}.sha256"' in script
    assert ".manifest.json" in script
    assert '"git_commit"' in script
    assert './scripts/verify_release_archive.sh "$out"' in script


def test_release_archive_verifier_checks_sidecars(tmp_path) -> None:
    archive = tmp_path / "lawvm-abcdef1.tar.gz"
    prefix = "lawvm-abcdef1/"
    data = b"hello\n"
    with tarfile.open(archive, "w:gz") as tar:
        root = tarfile.TarInfo(prefix.rstrip("/"))
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        info = tarfile.TarInfo(prefix + "README.md")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(archive.suffix + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    archive.with_suffix(archive.suffix + ".manifest.json").write_text(
        json.dumps(
            {
                "archive": archive.name,
                "archive_prefix": prefix,
                "git_commit": "abcdef1" + "0" * 33,
                "git_short": "abcdef1",
                "sha256": digest,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    subprocess.run(("bash", "scripts/verify_release_archive.sh", str(archive)), check=True)

    archive.with_suffix(archive.suffix + ".manifest.json").write_text(
        json.dumps(
            {
                "archive": archive.name,
                "archive_prefix": prefix,
                "git_commit": "abcdef1" + "0" * 33,
                "git_short": "abcdef1",
                "sha256": "0" * 64,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    result = subprocess.run(("bash", "scripts/verify_release_archive.sh", str(archive)), check=False)
    assert result.returncode == 1


def test_release_archive_verifier_rejects_unsafe_link_targets(tmp_path) -> None:
    archive = tmp_path / "lawvm-abcdef1.tar.gz"
    prefix = "lawvm-abcdef1/"
    with tarfile.open(archive, "w:gz") as tar:
        root = tarfile.TarInfo(prefix.rstrip("/"))
        root.type = tarfile.DIRTYPE
        tar.addfile(root)
        link = tarfile.TarInfo(prefix + "escape")
        link.type = tarfile.SYMTYPE
        link.linkname = "../outside"
        tar.addfile(link)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(archive.suffix + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    archive.with_suffix(archive.suffix + ".manifest.json").write_text(
        json.dumps(
            {
                "archive": archive.name,
                "archive_prefix": prefix,
                "git_commit": "abcdef1" + "0" * 33,
                "git_short": "abcdef1",
                "sha256": digest,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(("bash", "scripts/verify_release_archive.sh", str(archive)), check=False)
    assert result.returncode == 1


def test_release_hygiene_blocks_tracked_local_artifact_paths() -> None:
    script = Path("scripts/release_hygiene.sh").read_text(encoding="utf-8")
    assert '".tmp/"' in script
    assert '".farchive"' in script
    assert '".sqlite"' in script
    assert '".duckdb"' in script
    assert '".parquet"' in script
    assert "FAIL: tracked generated/local artifact paths found" in script


def test_release_hygiene_accounts_each_stage_before_returning_failure() -> None:
    script = Path("scripts/release_hygiene.sh").read_text(encoding="utf-8")

    assert "stage_failures=()" in script
    assert 'if "$function_name"; then' in script
    assert 'stage_failures+=("$number:$label")' in script
    assert "later stages were still run" in script
    for stage_call in (
        'run_stage 1 "release docs" stage_release_docs',
        'run_stage 2 "package build metadata" stage_package_build',
        'run_stage 3 "credential patterns in tracked files" stage_credentials',
        'run_stage 4 "developer-local paths in tracked files" stage_developer_paths',
        'run_stage 5 "tracked generated/local artifact paths" stage_artifact_paths',
        'run_stage 6 "large tracked files" stage_large_files',
        'run_stage 7 "distribution manifest and required semantic gates" '
        "stage_distribution_and_gates",
    ):
        assert stage_call in script


def test_release_hygiene_runs_later_stages_after_early_failure(tmp_path: Path) -> None:
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    (stub_bin / "uv").write_text("#!/usr/bin/env bash\nexit 23\n", encoding="utf-8")
    (stub_bin / "uv").chmod(0o755)

    environment = os.environ.copy()
    environment["PATH"] = f"{stub_bin}{os.pathsep}{environment['PATH']}"
    environment["LAWVM_RELEASE_TMPDIR"] = str(tmp_path / "release-tmp")
    result = subprocess.run(
        ("bash", "scripts/release_hygiene.sh", "--allow-dirty"),
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    output = result.stdout + result.stderr
    assert result.returncode == 1
    for stage in range(1, 8):
        assert f"=== [{stage}/7]" in output
    assert "Failed stages (later stages were still run)" in output
    assert "PASS: stage 6 (large tracked files)" in output
    # Stage 7 also uses `uv`, so the stub makes it fail after stage 6 passes.
    assert "FAIL: stage 7 (distribution manifest and required semantic gates)" in output


def _tracked_markdown_files() -> tuple[Path, ...]:
    output = subprocess.check_output(("git", "ls-files", "*.md"), text=True)
    return tuple(
        Path(line)
        for line in output.splitlines()
        if line and Path(line).parts[0:1] != ("notes_internal",)
    )
