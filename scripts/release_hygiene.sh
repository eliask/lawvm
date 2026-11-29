#!/usr/bin/env bash
# release_hygiene.sh - deterministic public release-safety checks.
#
# This script checks only mechanically decidable propositions. It does not
# adjudicate whether current prose, durable names, schemas, or commit narrative
# truthfully describe the system. That separate reviewer-owned gate is defined
# in notes/SEMANTIC_RELEASE_HYGIENE.md.
#
# Usage:
#   ./scripts/release_hygiene.sh
#   ./scripts/release_hygiene.sh --allow-dirty

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

# Release checks run pytest directly as well as through the shard runner.  Keep
# optional native math libraries from creating a hidden thread pool per test
# process; LawVM's semantic path does not rely on BLAS parallelism.
LAWVM_NATIVE_THREADS="${LAWVM_NATIVE_THREADS:-1}"
if [[ ! "$LAWVM_NATIVE_THREADS" =~ ^[1-9][0-9]*$ ]]; then
    echo "LAWVM_NATIVE_THREADS must be a positive integer" >&2
    exit 2
fi
export LAWVM_NATIVE_THREADS
export OMP_NUM_THREADS="$LAWVM_NATIVE_THREADS"
export OMP_THREAD_LIMIT="$LAWVM_NATIVE_THREADS"
export OPENBLAS_NUM_THREADS="$LAWVM_NATIVE_THREADS"
export MKL_NUM_THREADS="$LAWVM_NATIVE_THREADS"
export BLIS_NUM_THREADS="$LAWVM_NATIVE_THREADS"
export GOTO_NUM_THREADS="$LAWVM_NATIVE_THREADS"
export NUMEXPR_NUM_THREADS="$LAWVM_NATIVE_THREADS"
export VECLIB_MAXIMUM_THREADS="$LAWVM_NATIVE_THREADS"

ALLOW_DIRTY=0
if [ "${1:-}" = "--allow-dirty" ]; then
    ALLOW_DIRTY=1
elif [ "$#" -ne 0 ]; then
    echo "usage: $0 [--allow-dirty]" >&2
    exit 2
fi

if [ "$ALLOW_DIRTY" = "0" ] && [ -n "$(git status --short)" ]; then
    echo "FAIL: worktree is dirty; rerun from a clean release commit or pass --allow-dirty for local checks." >&2
    git status --short >&2
    exit 1
fi

stage_failures=()

run_stage() {
    local number="$1"
    local label="$2"
    local function_name="$3"
    local rc=0

    printf '\n=== [%s/7] %s ===\n' "$number" "$label"
    if "$function_name"; then
        echo "PASS: stage $number ($label)"
    else
        rc=$?
        echo "FAIL: stage $number ($label), exit $rc" >&2
        stage_failures+=("$number:$label")
    fi
}

stage_release_docs() (
    uv run python -m pytest tests/test_release_docs.py -q --override-ini="addopts="
)

stage_package_build() (
    release_tmp_root="${LAWVM_RELEASE_TMPDIR:-.tmp}"
    if ! mkdir -p "$release_tmp_root"; then
        echo "FAIL: release temporary root is not writable: $release_tmp_root"
        exit 1
    fi
    if ! build_log="$(mktemp "$release_tmp_root/release-build-log.XXXXXX")"; then
        echo "FAIL: could not allocate release build log under $release_tmp_root"
        exit 1
    fi
    if ! tmp_build_dir="$(mktemp -d "$release_tmp_root/release-build.XXXXXX")"; then
        echo "FAIL: could not allocate release build directory under $release_tmp_root"
        exit 1
    fi
    # uv warns (and our warning gate fails) if the cache sits inside the build
    # source tree. Keep the default cache outside the repo; honor an explicit
    # UV_CACHE_DIR from the caller. Preserve the stage exit status across the
    # EXIT trap so a Python SystemExit cannot be greenwashed by successful rm.
    _uv_cache_created=0
    if [ -n "${UV_CACHE_DIR:-}" ]; then
        uv_cache_dir="$UV_CACHE_DIR"
        mkdir -p "$uv_cache_dir"
    else
        if ! uv_cache_dir="$(mktemp -d "${TMPDIR:-/tmp}/lawvm-release-uv-cache.XXXXXX")"; then
            echo "FAIL: could not allocate uv cache outside the source tree"
            exit 1
        fi
        _uv_cache_created=1
    fi
    trap 'rc=$?; rm -rf "$tmp_build_dir" "$build_log"; if [ "$_uv_cache_created" -eq 1 ]; then rm -rf "$uv_cache_dir"; fi; exit "$rc"' EXIT
    UV_CACHE_DIR="$uv_cache_dir" uv build --out-dir "$tmp_build_dir" >"$build_log" 2>&1 || {
        cat "$build_log"
        echo "FAIL: package build failed"
        exit 1
    }
    # Explicit status check: run_stage invokes this under `if`, which disables set -e.
    if ! uv run python - "$build_log" "$tmp_build_dir" <<'PY'
from __future__ import annotations

import sys
from pathlib import Path
import tarfile
import tomllib
import zipfile

log_path = Path(sys.argv[1])
build_dir = Path(sys.argv[2])
log = log_path.read_text(encoding="utf-8", errors="replace")
allowed = {
    "warning: build_py: byte-compiling is disabled, skipping.",
    "warning: install_lib: byte-compiling is disabled, skipping.",
}
offenders = [
    line
    for line in log.splitlines()
    if (
        line.strip().lower().startswith("warning:")
        or "deprecationwarning" in line.lower()
        or "setuptoolsdeprecationwarning" in line.lower()
    )
    and line.strip().lower() not in allowed
]
if offenders:
    print(log)
    raise SystemExit("FAIL: package build emitted release-relevant warnings")

wheel_paths = sorted(build_dir.glob("*.whl"))
sdist_paths = sorted(build_dir.glob("*.tar.gz"))
if len(wheel_paths) != 1 or len(sdist_paths) != 1:
    raise SystemExit("FAIL: package build did not produce exactly one wheel and one sdist")

with zipfile.ZipFile(wheel_paths[0]) as wheel:
    wheel_names = set(wheel.namelist())
    metadata_name = next(name for name in wheel_names if name.endswith(".dist-info/METADATA"))
    metadata = wheel.read(metadata_name).decode("utf-8")
    entry_points_name = next(name for name in wheel_names if name.endswith(".dist-info/entry_points.txt"))
    entry_points = wheel.read(entry_points_name).decode("utf-8")

locked_versions = {
    package["version"] for package in tomllib.loads(Path("uv.lock").read_text())["package"]
    if package["name"] == "farchive"
}
if len(locked_versions) != 1:
    raise SystemExit("FAIL: expected one locked farchive version")
required_metadata = (
    "License-Expression: MIT",
    f"Requires-Dist: farchive=={locked_versions.pop()}",
    'Provides-Extra: analytics',
    'Requires-Dist: duckdb>=1.0; extra == "analytics"',
    'Requires-Dist: pyarrow>=15.0; extra == "analytics"',
)
metadata_headers = metadata.partition("\n\n")[0].splitlines()
missing_metadata = [line for line in required_metadata if line not in metadata_headers]
if missing_metadata:
    raise SystemExit("FAIL: wheel metadata missing: " + ", ".join(missing_metadata))

required_entry_points = (
    "lawvm = lawvm.runtime_frame_reserve:cli_main",
    "lawvm-uk-bootstrap = lawvm.uk_legislation.bootstrap:main",
    "lawvm-eu-cellar = lawvm.eu.cellar:main",
    "lawvm-us-bootstrap = lawvm.us_federal.bootstrap:main",
    "lawvm-fi-amendments = lawvm.finland.amendment_index:main",
)
missing_entry_points = [line for line in required_entry_points if line not in entry_points]
if missing_entry_points:
    raise SystemExit("FAIL: wheel entry points missing: " + ", ".join(missing_entry_points))

required_package_data = (
    "lawvm/finland/rulebook/generated/RULEBOOK.md",
    "lawvm/finland/rulebook/generated/RULE_INDEX.json",
)
missing_package_data = [name for name in required_package_data if name not in wheel_names]
if missing_package_data:
    raise SystemExit("FAIL: wheel missing package data: " + ", ".join(missing_package_data))

with tarfile.open(sdist_paths[0], "r:gz") as sdist:
    sdist_names = set(sdist.getnames())
sdist_missing = [
    name
    for name in required_package_data
    if not any(member.endswith("/" + name) for member in sdist_names)
]
if sdist_missing:
    raise SystemExit("FAIL: sdist missing package data: " + ", ".join(sdist_missing))
PY
    then
        echo "FAIL: package build metadata checks failed" >&2
        exit 1
    fi
    echo "PASS: package build metadata"
)

stage_credentials() (
    python3 - <<'PY'
from __future__ import annotations

import re
import subprocess
from pathlib import Path

private_key_re = re.compile(r"BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY")
literal_secret_re = re.compile(
    r"""(?ix)
    \b(api[_-]?key|secret|token|password)\b
    \s* [:=] \s*
    (?P<quote>['"])
    (?!(?:test|example|dummy|placeholder|changeme)(?P=quote))
    (?P<val>[^'"]{12,})
    (?P=quote)
    """
)
# A quoted value that is a (possibly stringized) Python type annotation is not a
# secret. Real credential literals are base64/hex/alnum and never contain the
# square brackets or spaced pipe of a generic/union type expression, whereas a
# forward-ref annotation like  token: "contextvars.Token[tuple[str, bytes] | None]"
# always does. Excluding that class kills the false positive without weakening
# detection of any actual credential shape.
type_annotation_re = re.compile(r"[\[\]]|\s\|\s")
offenders: list[str] = []
for raw in subprocess.check_output(("git", "ls-files", "-z")).split(b"\0"):
    if not raw:
        continue
    path = Path(raw.decode())
    if not path.exists() or not path.is_file():
        continue
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        continue
    for line_no, line in enumerate(text.splitlines(), start=1):
        if private_key_re.search(line):
            offenders.append(f"{path}:{line_no}: {line.strip()}")
            continue
        m = literal_secret_re.search(line)
        if m and not type_annotation_re.search(m.group("val")):
            offenders.append(f"{path}:{line_no}: {line.strip()}")
if offenders:
    print("\n".join(offenders))
    raise SystemExit("FAIL: suspicious credential-like literal found in tracked files")
print("PASS: no credential-like tracked-file literals")
PY
)

stage_developer_paths() (
    python3 - <<'PY'
from __future__ import annotations

import re
import subprocess
from pathlib import Path

excluded_prefixes = ("viewer/vendor/",)
excluded_paths = {"tests/test_release_docs.py"}
developer_path_re = re.compile(r"(?<![A-Za-z0-9._~-])/(?:home|Users)/(?:[^\s/'\"<>]+)")
offenders: list[str] = []
for raw in subprocess.check_output(("git", "ls-files", "-z")).split(b"\0"):
    if not raw:
        continue
    name = raw.decode()
    if name in excluded_paths or name.split("/", 1)[0] == "notes_internal" or name.startswith(excluded_prefixes):
        continue
    path = Path(name)
    if not path.exists() or not path.is_file():
        continue
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        continue
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = developer_path_re.search(line)
        if match:
            offenders.append(f"{path}:{line_no}:{match.start() + 1}: developer-local path")
if offenders:
    print("\n".join(offenders))
    raise SystemExit("FAIL: developer-local path found in tracked files")
print("PASS: no developer-local tracked-file paths")
PY
)

stage_artifact_paths() (
    python3 - <<'PY'
from __future__ import annotations

import subprocess
from pathlib import PurePosixPath

forbidden_prefixes = (
    ".tmp/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
)
forbidden_suffixes = (
    ".farchive",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".duckdb",
    ".parquet",
)
forbidden_names = {
    "lawvm-release.tar.gz",
}
offenders: list[str] = []
for raw in subprocess.check_output(("git", "ls-files", "-z")).split(b"\0"):
    if not raw:
        continue
    name = raw.decode()
    path = PurePosixPath(name)
    if name.startswith(forbidden_prefixes) or name.endswith(forbidden_suffixes) or path.name in forbidden_names:
        offenders.append(name)
if offenders:
    print("\n".join(offenders))
    raise SystemExit("FAIL: tracked generated/local artifact paths found")
print("PASS: no tracked generated/local artifact paths")
PY
)

stage_large_files() (
    python3 - <<'PY'
from __future__ import annotations

import subprocess
from pathlib import Path

limit = 25 * 1024 * 1024
paths = subprocess.check_output(("git", "ls-files", "-z")).split(b"\0")
large: list[tuple[str, int]] = []
for raw in paths:
    if not raw:
        continue
    path = Path(raw.decode())
    if path.exists() and path.is_file():
        size = path.stat().st_size
        if size > limit:
            large.append((str(path), size))
if large:
    for path, size in large:
        print(f"{path}\t{size}")
    raise SystemExit("FAIL: large tracked files found")
print("PASS: no tracked files over 25 MiB")
PY
)

stage_distribution_and_gates() (
    uv run lawvm-release-gates
)

run_stage 1 "release docs" stage_release_docs
run_stage 2 "package build metadata" stage_package_build
run_stage 3 "credential patterns in tracked files" stage_credentials
run_stage 4 "developer-local paths in tracked files" stage_developer_paths
run_stage 5 "tracked generated/local artifact paths" stage_artifact_paths
run_stage 6 "large tracked files" stage_large_files
run_stage 7 "distribution manifest and required semantic gates" stage_distribution_and_gates

if [ "${#stage_failures[@]}" -ne 0 ]; then
    printf '\n=== DETERMINISTIC RELEASE HYGIENE FAILED ===\n' >&2
    printf 'Failed stages (later stages were still run): %s\n' "${stage_failures[*]}" >&2
    exit 1
fi

echo ""
echo "=== DETERMINISTIC RELEASE HYGIENE GREEN ==="
echo "Semantic review remains required: notes/SEMANTIC_RELEASE_HYGIENE.md"
