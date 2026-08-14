#!/usr/bin/env bash
# Start only the credential-free official Korean acquisition lanes.
#
# Authenticated Law Center/data.go/Gazette/Assembly/government-draft lanes are
# intentionally not substituted here: when their credentials are available,
# run launch_korea_acquisitions.sh with the corresponding explicit scopes.
# The full-list form is currently returning a typed provider error page in
# live validation, so keep the long-lived default service green on ELIS and
# opt into the form probe explicitly with LAWVM_KR_LANES.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export LAWVM_KR_LANES="${LAWVM_KR_LANES:-elis_local}"
export LAWVM_KR_SYSTEMD_UNIT="${LAWVM_KR_SYSTEMD_UNIT:-lawvm-kr-public}"
export LAWVM_KR_RUN_ID="${LAWVM_KR_RUN_ID:-kr-public-$(date -u +%Y%m%dT%H%M%SZ)}"
export LAWVM_KR_RETRY_ATTEMPTS="${LAWVM_KR_RETRY_ATTEMPTS:-30}"
export LAWVM_KR_MAX_RETRY_SLEEP_SECONDS="${LAWVM_KR_MAX_RETRY_SLEEP_SECONDS:-900}"
export LAWVM_KR_TIMEOUT_SECONDS="${LAWVM_KR_TIMEOUT_SECONDS:-120}"
export LAWVM_KR_DELAY_SECONDS="${LAWVM_KR_DELAY_SECONDS:-1.0}"
export LAWVM_KR_MIN_FREE_GIB="${LAWVM_KR_MIN_FREE_GIB:-200}"

exec "${ROOT_DIR}/scripts/launch_korea_acquisitions.sh" "$@"
