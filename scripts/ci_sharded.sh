#!/usr/bin/env bash
# ci_sharded.sh — aggregate CI gate using named pytest shards.
#
# This is the shared implementation for the canonical local gate
# (./scripts/ci.sh), CI matrix design, and local diagnosis.
# Usage:
#   ./scripts/ci_sharded.sh
#   ./scripts/ci_sharded.sh --affected src/lawvm/norway/replay.py tests/test_norway_replay.py
#   ./scripts/ci_sharded.sh --shard norway
#   ./scripts/ci_sharded.sh --shards "norway sweden eu"
#   ./scripts/ci_sharded.sh --shards "frontends modules"
#   LAWVM_CI_SHARDS="norway sweden eu" ./scripts/ci_sharded.sh
#   LAWVM_CI_SHARDS="frontends modules" ./scripts/ci_sharded.sh
#   LAWVM_CI_SHARDS="norway,sweden,eu" ./scripts/ci_sharded.sh
#   LAWVM_CI_AFFECTED_PATHS="src/lawvm/norway/replay.py tests/test_norway_replay.py" ./scripts/ci_sharded.sh
#   # primary timing file: .tmp/ci-shard-timings/${LAWVM_CI_TIMING_RUN_ID}.jsonl
#   LAWVM_CI_TIMING_JSONL=.tmp/ci-shard-timings.jsonl ./scripts/ci_sharded.sh
#   LAWVM_CI_TIMING_JSONL=0 ./scripts/ci_sharded.sh   # disable timing capture
#   LAWVM_CI_TIMING_HISTORY_JSONL=.tmp/ci-shard-timings/history.jsonl ./scripts/ci_sharded.sh
#   LAWVM_CI_TIMING_RUN_ID=local-full-1 ./scripts/ci_sharded.sh
#   LAWVM_CI_PARALLEL_SHARDS=2 LAWVM_CI_MEMCAP=32G ./scripts/ci_sharded.sh
#
# When entered through ci.sh, LAWVM_CI_MEMCAP is the one aggregate cgroup
# budget (32G by default), and parallel batches plan against that budget minus
# scheduler headroom.  ci.sh does not create a separate per-shard cap.

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

# The semantic engine has no BLAS-sized numeric kernel.  Keep optional native
# math libraries from multiplying each bounded pytest shard's process budget;
# an intentional numeric workload may override the single shared budget with
# LAWVM_NATIVE_THREADS=<positive integer>.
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

LAWVM_CI_PARALLEL_SHARDS="${LAWVM_CI_PARALLEL_SHARDS:-1}"
if [[ ! "$LAWVM_CI_PARALLEL_SHARDS" =~ ^[1-9][0-9]*$ ]]; then
    echo "LAWVM_CI_PARALLEL_SHARDS must be a positive integer" >&2
    exit 2
fi
if [[ "$LAWVM_CI_PARALLEL_SHARDS" -gt 1 && -z "${LAWVM_CI_MEMCAP:-}" ]]; then
    echo "LAWVM_CI_PARALLEL_SHARDS>1 requires LAWVM_CI_MEMCAP" >&2
    echo "Set the aggregate cap explicitly (for example LAWVM_CI_MEMCAP=32G)." >&2
    exit 2
fi
export LAWVM_CI_PARALLEL_SHARDS

DEFAULT_SHARD_GROUPS="frontends modules"
# Static-check the WHOLE tree, not a drift-prone script allowlist. An earlier
# allowlist (test_shard.py + 4 named uk scripts) silently exempted ~85 of the 90
# scripts/*.py from ruff+ty, so a type error outside src/ or tests/ passed the
# gate green (#225). A directory glob cannot drift out of coverage.
STATIC_CHECK_PATHS=(
    src/lawvm/
    tests/
    scripts/
)

AFFECTED_PATHS=()
AFFECTED_REQUESTED=0
REQUESTED_SHARDS=()
DOCS_ONLY_AFFECTED=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --affected)
            AFFECTED_REQUESTED=1
            shift
            while [[ $# -gt 0 && "$1" != --* ]]; do
                AFFECTED_PATHS+=("$1")
                shift
            done
            ;;
        --shard)
            shift
            if [[ $# -eq 0 ]]; then
                echo "--shard requires a shard name" >&2
                exit 2
            fi
            REQUESTED_SHARDS+=("$1")
            shift
            ;;
        --shards)
            shift
            if [[ $# -eq 0 ]]; then
                echo "--shards requires a comma- or space-separated shard list" >&2
                exit 2
            fi
            shard_list="${1//,/ }"
            # shellcheck disable=SC2206
            shard_items=($shard_list)
            REQUESTED_SHARDS+=("${shard_items[@]}")
            shift
            ;;
        --help|-h)
            sed -n '1,20p' "$0"
            exit 0
            ;;
        *)
            echo "Unknown argument: $1" >&2
            echo "Usage: $0 [--affected PATH ...]" >&2
            exit 2
            ;;
    esac
done

if [[ ${#AFFECTED_PATHS[@]} -gt 0 && ${#REQUESTED_SHARDS[@]} -gt 0 ]]; then
    echo "--affected cannot be combined with --shard/--shards" >&2
    exit 2
fi

if [[ ${#AFFECTED_PATHS[@]} -eq 0 && -n "${LAWVM_CI_AFFECTED_PATHS:-}" ]]; then
    # shellcheck disable=SC2206
    AFFECTED_PATHS=(${LAWVM_CI_AFFECTED_PATHS})
fi

if [[ "$AFFECTED_REQUESTED" -eq 1 && ${#AFFECTED_PATHS[@]} -eq 0 ]]; then
    echo "--affected requires at least one path or LAWVM_CI_AFFECTED_PATHS." >&2
    echo "Add an affected-shard mapping if the path is unmapped, or run ./scripts/ci.sh / ./scripts/ci.sh --shards \"frontends modules\" explicitly." >&2
    exit 2
fi

ALL_BOUNDED_SHARDS="$(./scripts/test_shard.sh expand $DEFAULT_SHARD_GROUPS | tr '\n' ' ')"

if [[ ${#AFFECTED_PATHS[@]} -gt 0 ]]; then
    if ! AFFECTED_OUTPUT="$(./scripts/test_shard.sh affected "${AFFECTED_PATHS[@]}")"; then
        echo "$AFFECTED_OUTPUT" >&2
        exit 2
    fi
    mapfile -t AFFECTED_SHARDS <<< "$AFFECTED_OUTPUT"
    if [[ ${#AFFECTED_SHARDS[@]} -eq 1 && -z "${AFFECTED_SHARDS[0]}" ]]; then
        AFFECTED_SHARDS=()
    fi
    if [[ "${AFFECTED_SHARDS[*]}" == "all" ]]; then
        SHARDS="$ALL_BOUNDED_SHARDS"
    else
        SHARDS="${AFFECTED_SHARDS[*]}"
    fi
elif [[ ${#REQUESTED_SHARDS[@]} -gt 0 ]]; then
    SHARDS="${REQUESTED_SHARDS[*]}"
elif [[ -n "${LAWVM_CI_SHARDS:-}" ]]; then
    SHARDS="$LAWVM_CI_SHARDS"
else
    SHARDS="$ALL_BOUNDED_SHARDS"
fi
SHARDS="${SHARDS//,/ }"
if [[ -n "$SHARDS" ]]; then
    mapfile -t EXPANDED_SHARDS < <(./scripts/test_shard.sh expand $SHARDS)
    mapfile -t ORDERED_SHARDS < <(./scripts/test_shard.sh order-execution "${EXPANDED_SHARDS[@]}")
    SHARDS="${ORDERED_SHARDS[*]}"
else
    SHARDS=""
fi
if [[ ${#AFFECTED_PATHS[@]} -gt 0 && -z "$SHARDS" ]]; then
    DOCS_ONLY_AFFECTED=1
    for path in "${AFFECTED_PATHS[@]}"; do
        normalized="${path//\\//}"
        if [[ ! "$normalized" =~ ^(docs|notes|jurisdictions/(us/spec|switzerland/spec))/ && ! "$normalized" =~ ^jurisdictions/(eu|uk|us)/README\.md$ && "$normalized" != "jurisdictions/README.md" && ! "$normalized" =~ ^[^/]+\.md$ && "$normalized" != "LICENSE" ]]; then
            DOCS_ONLY_AFFECTED=0
            break
        fi
    done
fi
PYTEST_SELECTORS=()
if [[ ${#AFFECTED_PATHS[@]} -gt 0 ]]; then
    only_test_paths=1
    for path in "${AFFECTED_PATHS[@]}"; do
        if [[ ! "$path" =~ ^tests/test_.*\.py(::.*)?$ ]]; then
            only_test_paths=0
            break
        fi
    done
    # Safe micro-optimization: a source change still runs the full affected
    # shard; test-only edits in one shard can run just those files/nodes.
    if [[ "$only_test_paths" -eq 1 && "$SHARDS" != *" "* && "$SHARDS" != "all" ]]; then
        PYTEST_SELECTORS=("${AFFECTED_PATHS[@]}")
    fi
fi
if [[ "$DOCS_ONLY_AFFECTED" -eq 1 ]]; then
    echo "=== [affected docs-only] no CI execution required ==="
    echo "Affected paths: ${AFFECTED_PATHS[*]}"
    echo "Selected shards: (none)"
    echo ""
    echo "=== SHARDED CI GREEN ==="
    exit 0
fi
TIMING_LATEST_JSONL=".tmp/ci-shard-timings/latest.jsonl"
TIMING_HISTORY_JSONL="${LAWVM_CI_TIMING_HISTORY_JSONL:-.tmp/ci-shard-timings/history.jsonl}"
if [[ "$TIMING_HISTORY_JSONL" == "0" || "$TIMING_HISTORY_JSONL" == "none" ]]; then
    TIMING_HISTORY_JSONL=""
fi
TIMING_JSONL_REQUEST="${LAWVM_CI_TIMING_JSONL:-}"
if [[ "$TIMING_JSONL_REQUEST" == "0" || "$TIMING_JSONL_REQUEST" == "none" ]]; then
    TIMING_JSONL=""
else
    if [[ -z "${LAWVM_CI_TIMING_RUN_ID:-}" ]]; then
        LAWVM_CI_TIMING_RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)-$$"
    fi
    TIMING_JSONL="${TIMING_JSONL_REQUEST:-.tmp/ci-shard-timings/${LAWVM_CI_TIMING_RUN_ID}.jsonl}"
fi
TIMING_HISTORY_APPENDED=0
append_ci_timing_history() {
    # Failed and green runs both keep this run's records.  Do not invent a row.
    if [[ "${TIMING_HISTORY_APPENDED}" -eq 1 ]]; then
        return 0
    fi
    TIMING_HISTORY_APPENDED=1
    if [[ -z "${TIMING_JSONL:-}" || ! -e "$TIMING_JSONL" ]]; then
        return 0
    fi
    if [[ "$TIMING_JSONL" != "$TIMING_LATEST_JSONL" ]]; then
        mkdir -p "$(dirname "$TIMING_LATEST_JSONL")" || true
        cp "$TIMING_JSONL" "$TIMING_LATEST_JSONL" || true
    fi
    if [[ -n "${TIMING_HISTORY_JSONL:-}" && "$TIMING_HISTORY_JSONL" != "$TIMING_JSONL" ]]; then
        mkdir -p "$(dirname "$TIMING_HISTORY_JSONL")" || true
        cat "$TIMING_JSONL" >> "$TIMING_HISTORY_JSONL" || true
        echo "Timing history JSONL: $TIMING_HISTORY_JSONL"
    fi
    return 0
}
if [[ -n "$TIMING_JSONL" ]]; then
    mkdir -p "$(dirname "$TIMING_JSONL")" "$(dirname "$TIMING_LATEST_JSONL")"
    : > "$TIMING_JSONL"
    : > "$TIMING_LATEST_JSONL"
    export LAWVM_SHARD_TIMING_JSONL="$TIMING_JSONL"
    export LAWVM_SHARD_TIMING_RUN_ID="$LAWVM_CI_TIMING_RUN_ID"
    trap 'append_ci_timing_history' EXIT
fi

echo "=== [1/6] ruff check ==="
uv run ruff check "${STATIC_CHECK_PATHS[@]}" --no-fix 2>&1 || {
    echo "FAIL: ruff found issues. Fix before finishing."
    exit 1
}
echo "PASS: ruff"

echo ""
echo "=== [1b/6] advisory complexity report ==="
# Committed range HEAD^..HEAD, including a clean checkout. Growth can be
# necessary. --working-tree is the uncommitted mode. Exit 0 always.
uv run python scripts/complexity_diff_report.py --base HEAD^ || true
echo "ADVISORY: complexity report is non-gating"

echo ""
echo "=== [4c/6] fail-fast AST ratchets ==="
mapfile -t FAIL_FAST_AST_FILES < <(./scripts/test_shard.sh fail-fast-files ast)
uv run pytest -n 0 --tb=line "${FAIL_FAST_AST_FILES[@]}" -q || {
    echo "FAIL: fail-fast AST ratchet red."
    exit 1
}
echo "PASS: fail-fast AST ratchets"

echo ""
echo "=== [4b/6] whole-graph PY-001 (PEP 563 curtain) ==="
# Always-on whole-graph curtain: --affected must not skip PEP-563 reintroduction
# (regression class after the 2026-08-20 PEP-649 adopt commit).  Run with the
# cheap AST ratchets so a PEP-563 hit dies before naming inventory and ty.
uv run pytest -n 0 --tb=line \
    tests/test_frozen_slots_discipline.py::test_repo_does_not_use_pep563_future_annotations_on_the_python314_floor \
    -q || {
    echo "FAIL: PY-001 PEP-563 whole-graph curtain red."
    exit 1
}
echo "PASS: PY-001 whole-graph curtain"

echo ""
echo "=== [4d/6] fail-fast inventory ratchets ==="
mapfile -t FAIL_FAST_INVENTORY_FILES < <(./scripts/test_shard.sh fail-fast-files inventory)
uv run pytest -n 0 --tb=line "${FAIL_FAST_INVENTORY_FILES[@]}" -q || {
    echo "FAIL: fail-fast inventory ratchet red."
    exit 1
}
echo "PASS: fail-fast inventory ratchets"

echo ""
echo "=== [2/6] ty check ==="
# The PDF ingestion lane is an optional runtime extra, but its guarded imports
# are still part of the statically checked source tree.  Resolve that declared
# extra for the type pass so a fresh `uv sync` environment does not turn an
# intentional optional dependency into 24 unresolved-import diagnostics.
uv run --extra pdf ty check "${STATIC_CHECK_PATHS[@]}" 2>&1 || {
    echo "FAIL: ty found type errors."
    exit 1
}
echo "PASS: ty"

echo ""
echo "=== [3/6] shard ownership ==="
./scripts/test_shard.sh validate || {
    echo "FAIL: pytest shard ownership is invalid."
    exit 1
}
echo "PASS: shard ownership"

echo ""
echo "=== [4/6] boundary guards ==="
./scripts/test_shard.sh run boundary || {
    echo "FAIL: boundary shard failed."
    exit 1
}
echo "PASS: boundary"

echo ""
echo "=== [5/6] bounded pytest shards ==="
if [[ ${#AFFECTED_PATHS[@]} -gt 0 ]]; then
    echo "Affected paths: ${AFFECTED_PATHS[*]}"
    if [[ -n "$SHARDS" ]]; then
        echo "Selected shards: $SHARDS"
    else
        echo "Selected shards: (none)"
    fi
fi
if [[ "$LAWVM_CI_PARALLEL_SHARDS" -gt 1 && "$SHARDS" == *" "* && ${#PYTEST_SELECTORS[@]} -eq 0 ]]; then
    if [[ -n "$TIMING_JSONL" ]]; then
        ./scripts/test_shard.sh run-batch \
            --max-parallel "$LAWVM_CI_PARALLEL_SHARDS" \
            --timing-jsonl "$TIMING_JSONL" \
            $SHARDS || {
                echo "FAIL: parallel shard batch failed."
                exit 1
            }
    else
        ./scripts/test_shard.sh run-batch \
            --max-parallel "$LAWVM_CI_PARALLEL_SHARDS" \
            $SHARDS || {
                echo "FAIL: parallel shard batch failed."
                exit 1
            }
    fi
else
    for shard in $SHARDS; do
        echo ""
        if [[ ${#PYTEST_SELECTORS[@]} -gt 0 ]]; then
            ./scripts/test_shard.sh run "$shard" -- "${PYTEST_SELECTORS[@]}" || {
                echo "FAIL: shard $shard failed."
                exit 1
            }
            continue
        fi
        ./scripts/test_shard.sh run "$shard" || {
            echo "FAIL: shard $shard failed."
            exit 1
        }
    done
fi
echo "PASS: bounded pytest shards"

echo ""
echo "=== [6/6] release hygiene ==="
./scripts/release_hygiene.sh --allow-dirty || {
    echo "FAIL: release hygiene gate failed."
    exit 1
}

echo ""
echo "=== SHARDED CI GREEN ==="
if [[ -n "$TIMING_JSONL" ]]; then
    echo "Timing JSONL: $TIMING_JSONL"
    ./scripts/test_shard.sh timings "$TIMING_JSONL" || {
        echo "FAIL: shard timing report is invalid."
        exit 1
    }
    append_ci_timing_history
fi
