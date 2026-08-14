#!/usr/bin/env bash
set -euo pipefail

# Adjacent-snapshot replay is a candidate/evidence benchmark only.  Its full
# account stays on the secondary-disk farchive and exits nonzero when residuals
# remain; systemd keeps the long run isolated from acquisition services.
repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
uv_bin="$(command -v uv || true)"
if [[ -z "$uv_bin" ]]; then
  echo "error: uv is not available on PATH" >&2
  exit 2
fi

db_path="${LAWVM_KR_DB:-./data/korea.farchive}"
run_id="${LAWVM_KR_REPLAY_BENCH_RUN_ID:-kr-replay-bench-$(date -u +%Y%m%dT%H%M%SZ)}"
max_locators="${LAWVM_KR_REPLAY_BENCH_MAX_LOCATORS:-0}"

exec systemd-run --user --unit=lawvm-kr-replay-bench-full --collect \
  -p MemoryMax=8G -p OOMPolicy=stop \
  --working-directory="$repo_root" \
  env UV_CACHE_DIR=/tmp/uv-cache \
  "$uv_bin" run lawvm kr-replay-bench --db "$db_path" \
    --max-locators "$max_locators" --store-manifest --run-id "$run_id"
