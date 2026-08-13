#!/usr/bin/env bash
set -euo pipefail

# Full historical observed-state indexing is deliberately source-only.  Keep
# the potentially large dossier on the secondary-disk farchive and cap the
# parser's memory so a strict residual run cannot take down the crawlers.
repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"
uv_bin="$(command -v uv || true)"
if [[ -z "$uv_bin" ]]; then
  echo "error: uv is not available on PATH" >&2
  exit 2
fi

db_path="${LAWVM_KR_DB:-./data/korea.farchive}"
run_id="${LAWVM_KR_INDEX_RUN_ID:-kr-observed-index-$(date -u +%Y%m%dT%H%M%SZ)}"
max_locators="${LAWVM_KR_INDEX_MAX_LOCATORS:-0}"
max_revisions="${LAWVM_KR_INDEX_MAX_REVISIONS:-0}"

exec systemd-run --user --unit=lawvm-kr-observed-index-full --collect \
  -p MemoryMax=8G -p OOMPolicy=stop \
  --working-directory="$repo_root" \
  env UV_CACHE_DIR=/tmp/uv-cache \
  "$uv_bin" run lawvm kr-observed-index \
    --db "$db_path" \
    --max-locators "$max_locators" \
    --max-revisions "$max_revisions" \
    --store-manifest \
    --run-id "$run_id"
