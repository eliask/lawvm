#!/usr/bin/env bash
# ci.sh — canonical local CI gate.
#
# Every agent (worktree or main) MUST pass this before finishing work.
# Usage:
#   ./scripts/ci.sh
#   ./scripts/ci.sh --affected src/lawvm/norway/replay.py tests/test_norway_replay.py
#   ./scripts/ci.sh --shard norway
#   ./scripts/ci.sh --shards "norway sweden eu"
#
# Delegates to ci_sharded.sh so the canonical gate and shard/matrix gate do
# not drift. With no arguments this runs all bounded shards; --affected selects
# the conservative shard subset for touched paths.
#
# Exit 0 = all green, nonzero = broken.

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

# Every `uv run`/`uv sync` in the gate uses uv.lock exactly. A pyproject edit
# without a matching lock refresh fails here instead of re-resolving silently.
export UV_LOCKED=1

# The canonical gate is one aggregate workload: ruff, ty, ownership/boundary
# checks, the selected xdist shard(s), and release hygiene.  Cap that workload
# once at the process-group boundary.  A per-shard wrapper is not equivalent:
# it permits the runner and adjacent shards/checks to exceed the intended
# budget, and it makes an xdist worker's OOM look like an unexplained test
# failure.
#
# A lower cap is allowed for local diagnosis; a value above 32 GiB is rejected.
# 32G is the aggregate ceiling for the *sum* of packed shards (owner,
# 2026-09-11), not a per-shard budget, on a ~96G host with other work.
# Use the explicit marker only when an outer systemd scope already owns
# this exact cap.
CI_MEMCAP="${LAWVM_CI_AGGREGATE_MEMCAP:-${LAWVM_CI_MEMCAP:-32G}}"
# Canonical gate packs independent shards under the aggregate cap.  Direct
# ci_sharded.sh stays serial unless this variable is set.  Override with
# LAWVM_CI_PARALLEL_SHARDS=1 to force serial.
if [[ -z "${LAWVM_CI_PARALLEL_SHARDS:-}" ]]; then
    LAWVM_CI_PARALLEL_SHARDS=4
    export LAWVM_CI_PARALLEL_SHARDS
fi
if [[ ! "$CI_MEMCAP" =~ ^([1-9]|[12][0-9]|3[0-2])G$ ]]; then
    echo "LAWVM_CI_RESOURCE_CAP_INVALID: aggregate cap must be 1G..32G (got $CI_MEMCAP)" >&2
    exit 2
fi

# Keep --help usable in minimal containers and test discovery environments;
# it does not start a heavy command.  An actual gate always takes the scoped
# path below.
if [[ $# -eq 1 && ( "$1" == "--help" || "$1" == "-h" ) ]]; then
    LAWVM_CI_MEMCAP="$CI_MEMCAP" exec ./scripts/ci_sharded.sh "$@"
fi

if [[ "${LAWVM_CI_SYSTEMD_SCOPE:-}" != "$CI_MEMCAP" ]]; then
    if ! command -v systemd-run >/dev/null 2>&1; then
        echo "LAWVM_CI_RESOURCE_SCOPE_UNAVAILABLE: systemd-run is required for the aggregate ${CI_MEMCAP} CI cap; refusing uncapped execution" >&2
        exit 78
    fi
    # Probe before the real run so a missing user bus/session cannot silently
    # downgrade the gate to an uncapped process tree.
    if ! systemd-run --user --scope -q -- true >/dev/null 2>&1; then
        echo "LAWVM_CI_RESOURCE_SCOPE_UNAVAILABLE: no usable systemd user scope for aggregate ${CI_MEMCAP} CI cap; refusing uncapped execution" >&2
        exit 78
    fi
    # systemd rejects MemoryHigh > MemoryMax.  On the default 32G aggregate
    # leave 4G of High headroom so reclaim can start before OOM; the old 16G
    # diagnostic cap keeps its 14G High.  Any other cap uses High=Max.
    memory_high="$CI_MEMCAP"
    if [[ "$CI_MEMCAP" == "32G" ]]; then
        memory_high="28G"
    elif [[ "$CI_MEMCAP" == "16G" ]]; then
        memory_high="14G"
    fi
    ci_path="${PATH:-/usr/local/bin:/usr/bin:/bin}"
    forwarded_env=(
        "PATH=$ci_path"
        "LAWVM_CI_SYSTEMD_SCOPE=$CI_MEMCAP"
        "LAWVM_CI_MEMCAP=$CI_MEMCAP"
    )
    # The scoped re-exec preserves CI/test knobs and an exact allowlist of
    # execution-footing controls without copying arbitrary host configuration.
    # The two scope markers above are authoritative and therefore excluded
    # from the pass-through loop.
    while IFS= read -r env_name; do
        case "$env_name" in
            LAWVM_CI_*|LAWVM_PYTEST_*)
                if [[ "$env_name" != "LAWVM_CI_SYSTEMD_SCOPE" && "$env_name" != "LAWVM_CI_MEMCAP" ]]; then
                    forwarded_env+=("$env_name=${!env_name}")
                fi
                ;;
            UV_NO_SYNC|UV_OFFLINE|UV_LOCKED|UV_PROJECT_ENVIRONMENT|UV_CACHE_DIR|PYTHONPATH)
                forwarded_env+=("$env_name=${!env_name}")
                ;;
        esac
    done < <(compgen -e | LC_ALL=C sort)
    # Offline builds use the index identity attached to their cached wheels.
    # Inherit its value by name so credentials stay out of the command line.
    index_env=()
    for env_name in UV_DEFAULT_INDEX UV_INDEX_URL; do
        if [[ -v "$env_name" ]]; then
            index_env+=("--setenv=$env_name")
        fi
    done
    exec systemd-run --user --wait --collect --pipe \
        "${index_env[@]}" \
        --property="MemoryMax=${CI_MEMCAP}" \
        --property="MemoryHigh=${memory_high}" \
        --property="MemorySwapMax=2G" \
        --property="TasksMax=1024" \
        --working-directory="$(pwd)" \
        env "${forwarded_env[@]}" \
            /bin/bash "$(pwd)/scripts/ci.sh" "$@"
fi

exec ./scripts/ci_sharded.sh "$@"
