#!/usr/bin/env bash
set -euo pipefail

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
uv_bin="$(command -v uv || true)"
if [[ -z "$uv_bin" ]]; then
  echo "error: uv is not available on PATH" >&2
  exit 2
fi

db_path="${LAWVM_KR_DB:-./data/korea.farchive}"
run_id="${LAWVM_KR_BENCH_RUN_ID:-kr-source-bench-$(date -u +%Y%m%dT%H%M%SZ)}"
max_locators="${LAWVM_KR_BENCH_MAX_LOCATORS:-0}"

exec systemd-run --user --unit=lawvm-kr-source-bench-full --collect \
  -p MemoryMax=4G -p OOMPolicy=stop \
  --working-directory="$repo_root" \
  env UV_CACHE_DIR=/tmp/uv-cache \
  "$uv_bin" run lawvm kr-bench --db "$db_path" \
    --max-locators "$max_locators" --store-manifest --run-id "$run_id"
