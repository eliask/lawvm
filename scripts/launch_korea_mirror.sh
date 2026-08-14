#!/usr/bin/env bash
# Long-lived public Korean source mirror.
#
# The default target is the large secondary disk.  The worker streams split
# Legalize-KR tar.zst releases directly into per-member farchive blobs and
# retains typed receipts; it never materializes the decompressed cache tree.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Use the checked-in relative data seam by default.  Only an explicit
# ``LAWVM_KR_MIRROR_*`` may tune the service, but the archive itself always
# routes through the checked-in relative symlink; do not consult the generic
# ``LAWVM_CANONICAL_DATA_ROOT`` or bake the secondary-disk mount into the
# launcher.
cd "${ROOT_DIR}"
DB_PATH="${LAWVM_KR_MIRROR_DB:-./data/korea.farchive}"
LOG_DIR="${LAWVM_KR_MIRROR_LOG_DIR:-./data/korea-logs}"
MEMORY_MAX_GB="${LAWVM_KR_MIRROR_MEMORY_MAX_GB:-24}"
MIN_FREE_GIB="${LAWVM_KR_MIRROR_MIN_FREE_GIB:-200}"
POLL_SECONDS="${LAWVM_KR_MIRROR_POLL_SECONDS:-1800}"
RUN_ID="${LAWVM_KR_MIRROR_RUN_ID:-}"
UNIT_NAME="${LAWVM_KR_MIRROR_SYSTEMD_UNIT:-lawvm-kr-mirror}"
PROXY_ONLY="${LAWVM_KR_MIRROR_PROXY_ONLY:-0}"
UV_BIN="${LAWVM_KR_UV_BIN:-$(command -v uv || true)}"

if [[ -z "${UV_BIN}" || "${UV_BIN}" != /* || ! -x "${UV_BIN}" ]]; then
  echo "kr_mirror_launch_blocked_uv_missing: set LAWVM_KR_UV_BIN to an executable absolute uv path" >&2
  exit 2
fi
if [[ ! "${MEMORY_MAX_GB}" =~ ^[1-9][0-9]*$ || ! "${MIN_FREE_GIB}" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  echo "kr_mirror_launch_blocked_bad_limits" >&2
  exit 2
fi
if [[ ! "${POLL_SECONDS}" =~ ^[0-9]+([.][0-9]+)?$ ]] || (( $(printf '%.0f' "${POLL_SECONDS}") < 60 )); then
  echo "kr_mirror_launch_blocked_bad_poll_seconds: minimum is 60" >&2
  exit 2
fi
if [[ ! "${UNIT_NAME}" =~ ^[A-Za-z0-9_.:@-]+$ ]]; then
  echo "kr_mirror_launch_blocked_bad_systemd_unit" >&2
  exit 2
fi
if [[ "${PROXY_ONLY}" != "0" && "${PROXY_ONLY}" != "1" ]]; then
  echo "kr_mirror_launch_blocked_bad_proxy_only" >&2
  exit 2
fi

mkdir -p "$(dirname "${DB_PATH}")" "${LOG_DIR}"
disk_probe="${DB_PATH}"
if [[ -L "${DB_PATH}" ]]; then
  disk_probe="$(readlink -f "${DB_PATH}")"
fi
avail_bytes="$(df --output=avail -B1 "${disk_probe}" | tail -n 1 | tr -d '[:space:]')"
min_bytes="$(UV_CACHE_DIR=/tmp/uv-cache "${UV_BIN}" run python -c 'import sys; print(int(float(sys.argv[1]) * 1024**3))' "${MIN_FREE_GIB}")"
if [[ ! "${avail_bytes}" =~ ^[0-9]+$ || "${avail_bytes}" -lt "${min_bytes}" ]]; then
  echo "kr_mirror_launch_blocked_low_disk: available=${avail_bytes:-unknown} required=${min_bytes}" >&2
  exit 2
fi

if ! systemd-run --user --pipe -p MemoryMax=1G --working-directory="${ROOT_DIR}" true >/dev/null 2>&1; then
  echo "kr_mirror_launch_blocked_systemd_user_bus_unavailable: run this launcher outside the sandbox or set up a user bus" >&2
  exit 2
fi

proxy_args=()
proxy_queries="${LAWVM_KR_PROXY_QUERIES:-외무공무원법}"
while IFS= read -r query; do
  [[ -z "${query}" ]] && continue
  proxy_args+=(--proxy-query "${query}")
done <<< "${proxy_queries}"

log_path="$(readlink -f "${LOG_DIR}")/mirror-$(date -u +%Y%m%dT%H%M%SZ).log"
command=(
  "${UV_BIN}" run lawvm kr-mirror
  --db "${DB_PATH}"
  --retry-attempts "${LAWVM_KR_MIRROR_RETRY_ATTEMPTS:-30}"
  --max-retry-sleep-seconds "${LAWVM_KR_MIRROR_MAX_RETRY_SLEEP_SECONDS:-900}"
  --timeout "${LAWVM_KR_MIRROR_TIMEOUT_SECONDS:-120}"
  --max-member-bytes "${LAWVM_KR_MIRROR_MAX_MEMBER_BYTES:-536870912}"
  --min-free-gib "${MIN_FREE_GIB}"
  --proxy-max-details "${LAWVM_KR_PROXY_MAX_DETAILS:-20}"
  --receipt-flush-every "${LAWVM_KR_MIRROR_RECEIPT_FLUSH_EVERY:-1000}"
  --batch-size "${LAWVM_KR_MIRROR_BATCH_SIZE:-512}"
  --compression-level "${LAWVM_KR_MIRROR_COMPRESSION_LEVEL:-1}"
  --progress
  --follow
  --poll-seconds "${POLL_SECONDS}"
  "${proxy_args[@]}"
)
if [[ "${PROXY_ONLY}" == "1" ]]; then
  command+=(--no-all-releases)
fi
if [[ -n "${RUN_ID}" ]]; then
  command+=(--run-id "${RUN_ID}")
fi

echo "kr_mirror_launcher=systemd-run"
echo "kr_mirror_unit=${UNIT_NAME}.service"
echo "kr_mirror_db=${DB_PATH}"
echo "kr_mirror_log=${log_path}"
echo "kr_mirror_free_bytes=${avail_bytes}"
echo "kr_mirror_proxy_only=${PROXY_ONLY}"
systemd-run --user --unit="${UNIT_NAME}" --collect \
  --setenv=PYTHONUNBUFFERED=1 \
  -p "MemoryMax=${MEMORY_MAX_GB}G" -p Restart=on-failure -p RestartSec=30 \
  -p "StandardOutput=append:${log_path}" -p "StandardError=append:${log_path}" \
  --working-directory="${ROOT_DIR}" "${command[@]}" &
echo "kr_mirror_pid=$!"
