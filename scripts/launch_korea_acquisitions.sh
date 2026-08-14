#!/usr/bin/env bash
# Resumable background launcher for the complete Korean K0 source mirror.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Keep the production data argument repository-relative.  The worktree's
# ``data/korea.farchive`` symlink is the sole archive routing seam; resolving
# it here would leak the backing mount into service state and make a run
# non-portable.  The generic ``LAWVM_CANONICAL_DATA_ROOT`` is intentionally
# not consulted here: Korea's archive routing is the checked-in relative
# symlink, and a separate location must be an explicit Korea-specific choice.
cd "${ROOT_DIR}"
DB_PATH="${LAWVM_KR_DB:-./data/korea.farchive}"
LOG_DIR="${LAWVM_KR_LOG_DIR:-.tmp/lawvm-kr-acquisition}"
MEMORY_MAX_GB="${LAWVM_KR_MEMORY_MAX_GB:-24}"
DELAY_SECONDS="${LAWVM_KR_DELAY_SECONDS:-0.5}"
RESERVE_REMAINING="${LAWVM_KR_RESERVE_REMAINING:-100}"
PAGE_SIZE="${LAWVM_KR_PAGE_SIZE:-100}"
MAX_PAGES="${LAWVM_KR_MAX_PAGES:-}"
MAX_ITEMS="${LAWVM_KR_MAX_ITEMS:-}"
RETRY_ATTEMPTS="${LAWVM_KR_RETRY_ATTEMPTS:-30}"
MAX_RETRY_SLEEP_SECONDS="${LAWVM_KR_MAX_RETRY_SLEEP_SECONDS:-900}"
TIMEOUT_SECONDS="${LAWVM_KR_TIMEOUT_SECONDS:-120}"
MIN_FREE_GIB="${LAWVM_KR_MIN_FREE_GIB:-200}"
RUN_ID="${LAWVM_KR_RUN_ID:-kr-full-$(date -u +%Y%m%dT%H%M%SZ)}"
UNIT_NAME="${LAWVM_KR_SYSTEMD_UNIT:-lawvm-kr-${RUN_ID}}"
LOG_PATH="${LOG_DIR}/${RUN_ID}.log"
DIAGNOSTICS_PATH="${LOG_DIR}/${RUN_ID}.diagnostics.jsonl"

mkdir -p "${LOG_DIR}"

all_lanes=(
  law_center_law law_center_effective law_center_history
  law_center_change_history law_center_article_history
  law_center_admin_rule law_center_admin_rule_history law_center_treaty
  law_center_local_law law_center_deleted law_center_system_diagram
  law_center_delegated_law law_center_local_link law_center_full_list
  gazette national_assembly government_draft elis_local data_go_law_list
)
lanes_explicit=0
if [[ -n "${LAWVM_KR_LANES+x}" ]]; then
  lanes_explicit=1
fi
lane_text="${LAWVM_KR_LANES:-${all_lanes[*]}}"
lane_text="${lane_text//,/ }"
read -r -a selected_lanes <<< "${lane_text}"
if (( ${#selected_lanes[@]} == 0 )); then
  echo "kr_acquisition_launch_blocked_no_lanes" >&2
  exit 2
fi

needs_law_center=0
needs_change_history=0
needs_article_history=0
needs_gazette=0
needs_assembly=0
needs_government_draft=0
needs_data_go=0
for lane in "${selected_lanes[@]}"; do
  case "${lane}" in
    law_center_law|law_center_effective|law_center_history|law_center_change_history|law_center_article_history|law_center_admin_rule|law_center_admin_rule_history|law_center_treaty|law_center_local_law|law_center_deleted|law_center_system_diagram|law_center_delegated_law|law_center_local_link)
      needs_law_center=1 ;;
    law_center_change_history) needs_change_history=1 ;;
    law_center_article_history) needs_article_history=1 ;;
    gazette) needs_gazette=1 ;;
    national_assembly) needs_assembly=1 ;;
    government_draft) needs_government_draft=1 ;;
    law_center_full_list|elis_local) ;;
    data_go_law_list) needs_data_go=1 ;;
    *)
      echo "kr_acquisition_launch_blocked_unknown_lane: ${lane}" >&2
      exit 2 ;;
  esac
  case "${lane}" in
    law_center_change_history) needs_change_history=1 ;;
    law_center_article_history) needs_article_history=1 ;;
    *) ;;
  esac
done

required_missing=()
if (( needs_law_center )) && [[ -z "${LAWVM_KR_LAW_CENTER_OC:-}" ]]; then
  required_missing+=(LAWVM_KR_LAW_CENTER_OC)
fi
if (( needs_gazette )) && [[ -z "${LAWVM_KR_GAZETTE_SERVICE_KEY:-}" ]]; then
  required_missing+=(LAWVM_KR_GAZETTE_SERVICE_KEY)
fi
if (( needs_assembly )) && [[ -z "${LAWVM_KR_ASSEMBLY_SERVICE_KEY:-}" ]]; then
  required_missing+=(LAWVM_KR_ASSEMBLY_SERVICE_KEY)
fi
if (( needs_government_draft )) && [[ -z "${LAWVM_KR_GOVERNMENT_DRAFT_OC:-}" ]]; then
  required_missing+=(LAWVM_KR_GOVERNMENT_DRAFT_OC)
fi
if (( lanes_explicit && needs_data_go )); then
  if [[ -z "${LAWVM_KR_DATA_GO_LAW_SERVICE_KEY:-}" ]]; then
    required_missing+=(LAWVM_KR_DATA_GO_LAW_SERVICE_KEY)
  fi
  if [[ -z "${LAWVM_KR_DATA_GO_LAW_QUERY:-}" ]]; then
    required_missing+=(LAWVM_KR_DATA_GO_LAW_QUERY)
  fi
fi

scope_missing=()
if (( needs_assembly )) && [[ -z "${LAWVM_KR_ASSEMBLY_ERACO:-}" ]]; then
  scope_missing+=(LAWVM_KR_ASSEMBLY_ERACO)
fi
if (( needs_change_history )) && [[ -z "${LAWVM_KR_LAW_CENTER_CHANGE_REG_DT:-}" ]]; then
  scope_missing+=(LAWVM_KR_LAW_CENTER_CHANGE_REG_DT)
fi
if (( needs_article_history )) && [[ -z "${LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT:-}" \
   && -z "${LAWVM_KR_LAW_CENTER_ARTICLE_ID:-}" ]]; then
  if [[ -z "${LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT:-}" \
     && -z "${LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT:-}" ]]; then
    scope_missing+=(
      LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT
      LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT
      LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT
    )
  elif [[ -z "${LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT:-}" ]]; then
    scope_missing+=(LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT)
  elif [[ -z "${LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT:-}" ]]; then
    scope_missing+=(LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT)
  fi
fi
if (( needs_article_history )) && [[ -n "${LAWVM_KR_LAW_CENTER_ARTICLE_ID:-}" \
   && -z "${LAWVM_KR_LAW_CENTER_ARTICLE_JO:-}" ]]; then
  scope_missing+=(LAWVM_KR_LAW_CENTER_ARTICLE_JO)
fi

if [[ "${LAWVM_KR_LAW_CENTER_OC:-}" == "test" || "${LAWVM_KR_GAZETTE_SERVICE_KEY:-}" == "test" ]]; then
  echo "kr_acquisition_launch_refused_test_credential: set real approved credentials before a full run" >&2
  exit 2
fi

if [[ "${LAWVM_KR_LAUNCH_ALLOW_PARTIAL:-0}" != "1" ]]; then
  preflight_blocked=0
  if (( ${#required_missing[@]} > 0 )); then
    printf 'kr_acquisition_launch_blocked_missing_configuration:' >&2
    printf ' %s' "${required_missing[@]}" >&2
    printf '\n' >&2
    preflight_blocked=1
  fi
  if (( ${#scope_missing[@]} > 0 )); then
    printf 'kr_acquisition_launch_blocked_missing_scope:' >&2
    printf ' %s' "${scope_missing[@]}" >&2
    printf '\n' >&2
    preflight_blocked=1
  fi
  if (( preflight_blocked )); then
    printf 'Set provider credentials and explicit date/ID scopes, or set LAWVM_KR_LAUNCH_ALLOW_PARTIAL=1 only for an explicitly partial run.\n' >&2
    exit 2
  fi
fi

UV_BIN="${LAWVM_KR_UV_BIN:-$(command -v uv || true)}"
if [[ -z "${UV_BIN}" || "${UV_BIN}" != /* || ! -x "${UV_BIN}" ]]; then
  echo "kr_acquisition_launch_blocked_uv_missing: set LAWVM_KR_UV_BIN to an executable absolute uv path" >&2
  exit 2
fi
if [[ ! "${UNIT_NAME}" =~ ^[A-Za-z0-9_.:@-]+$ ]]; then
  echo "kr_acquisition_launch_blocked_bad_systemd_unit: use only letters, digits, '.', '_', ':', '@', and '-'" >&2
  exit 2
fi
if [[ ! "${MEMORY_MAX_GB}" =~ ^[1-9][0-9]*$ ]]; then
  echo "kr_acquisition_launch_blocked_bad_memory_limit: LAWVM_KR_MEMORY_MAX_GB must be a positive integer" >&2
  exit 2
fi
if [[ ! "${PAGE_SIZE}" =~ ^[1-9][0-9]*$ || ! "${RETRY_ATTEMPTS}" =~ ^[0-9]+$ || ! "${MAX_RETRY_SLEEP_SECONDS}" =~ ^[0-9]+([.][0-9]+)?$ || ! "${TIMEOUT_SECONDS}" =~ ^[0-9]+([.][0-9]+)?$ || ! "${MIN_FREE_GIB}" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  echo "kr_acquisition_launch_blocked_bad_limits" >&2
  exit 2
fi
if [[ -n "${MAX_PAGES}" && ! "${MAX_PAGES}" =~ ^[1-9][0-9]*$ ]]; then
  echo "kr_acquisition_launch_blocked_bad_max_pages" >&2
  exit 2
fi
if [[ -n "${MAX_ITEMS}" && ! "${MAX_ITEMS}" =~ ^[1-9][0-9]*$ ]]; then
  echo "kr_acquisition_launch_blocked_bad_max_items" >&2
  exit 2
fi

mkdir -p "$(dirname "${DB_PATH}")"
# The production archive is deliberately a repository-relative symlink to the
# large canonical volume.  Apply the reserve check automatically for that
# path (and whenever an operator explicitly enables it), but do not let an
# isolated test/development database on the small workspace filesystem fail
# before the launcher reaches its systemd gate.  Custom paths can opt in with
# LAWVM_KR_ENFORCE_DISK_GUARD=1.
disk_guard_enabled="${LAWVM_KR_ENFORCE_DISK_GUARD:-}"
if [[ -z "${disk_guard_enabled}" ]]; then
  if [[ -L "${DB_PATH}" ]]; then
    disk_guard_enabled=1
  else
    disk_guard_enabled=0
  fi
fi
if [[ "${disk_guard_enabled}" == "1" ]]; then
  disk_probe="${DB_PATH}"
  if [[ ! -e "${disk_probe}" ]]; then
    disk_probe="$(dirname "${DB_PATH}")"
  fi
  if [[ -L "${DB_PATH}" ]]; then
    disk_probe="$(readlink -f "${DB_PATH}")"
  fi
  available_bytes="$(df --output=avail -B1 "${disk_probe}" | tail -n 1 | tr -d '[:space:]')"
  minimum_bytes="$(awk -v gib="${MIN_FREE_GIB}" 'BEGIN { printf "%.0f", gib * 1024 * 1024 * 1024 }')"
  if [[ ! "${available_bytes}" =~ ^[0-9]+$ || "${available_bytes}" -lt "${minimum_bytes}" ]]; then
    echo "kr_acquisition_launch_blocked_low_disk: available=${available_bytes:-unknown} required=${minimum_bytes}" >&2
    exit 2
  fi
fi

lane_args=()
for lane in "${selected_lanes[@]}"; do
  if [[ "${lane}" == "data_go_law_list" ]]; then
    continue
  fi
  lane_args+=(--lane "${lane}")
done

data_go_enabled=0
if (( needs_data_go )) && [[ -n "${LAWVM_KR_DATA_GO_LAW_SERVICE_KEY:-}" \
   && -n "${LAWVM_KR_DATA_GO_LAW_QUERY:-}" ]]; then
  lane_args+=(--lane data_go_law_list)
  data_go_enabled=1
elif (( needs_data_go )); then
  # The official data.go current-law index remains separately selectable, but
  # this account has no usable key/query.  Do not put a guaranteed blocking
  # lane into the full run; retain the omission as an orchestration receipt so
  # the source census cannot be mistaken for complete coverage.
  printf 'kr_acquisition_lane_omitted: data_go_law_list reason=credential_or_query_unavailable\n' \
    | tee -a "${LOG_PATH}" >&2
fi

command=(
  "${UV_BIN}" run lawvm kr-corpus
  --db "${DB_PATH}"
  --page-size "${PAGE_SIZE}"
  "${lane_args[@]}"
  --delay "${DELAY_SECONDS}"
  --reserve-remaining "${RESERVE_REMAINING}"
  --retry-attempts "${RETRY_ATTEMPTS}"
  --max-retry-sleep-seconds "${MAX_RETRY_SLEEP_SECONDS}"
  --timeout "${TIMEOUT_SECONDS}"
  --diagnostics "${DIAGNOSTICS_PATH}"
  --run-id "${RUN_ID}"
)

if [[ -n "${MAX_PAGES}" ]]; then
  command+=(--max-pages "${MAX_PAGES}")
fi
if [[ -n "${MAX_ITEMS}" ]]; then
  command+=(--max-items "${MAX_ITEMS}")
fi

# Date-scoped Law Center history operations must be supplied explicitly.  The
# full launcher never invents a date or silently narrows a source lane;
# operators can run it repeatedly with different dates/ranges as their source
# census requires.  An explicit partial run may bypass this preflight, but its
# typed acquisition residuals remain blocking in the run manifest.
if (( needs_change_history )) && [[ -n "${LAWVM_KR_LAW_CENTER_CHANGE_REG_DT:-}" ]]; then
  command+=(--param "law_center_change_history=regDt=${LAWVM_KR_LAW_CENTER_CHANGE_REG_DT}")
fi
if (( data_go_enabled )); then
  command+=(--param "data_go_law_list=query=${LAWVM_KR_DATA_GO_LAW_QUERY}")
fi
if (( needs_assembly )) && [[ -n "${LAWVM_KR_ASSEMBLY_ERACO:-}" ]]; then
  command+=(--param "national_assembly=ERACO=${LAWVM_KR_ASSEMBLY_ERACO}")
fi
if (( needs_article_history )) && [[ -n "${LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT:-}" ]]; then
  command+=(--param "law_center_article_history=regDt=${LAWVM_KR_LAW_CENTER_ARTICLE_REG_DT}")
elif (( needs_article_history )) && [[ -n "${LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT:-}" ]]; then
  command+=(--param "law_center_article_history=fromRegDt=${LAWVM_KR_LAW_CENTER_ARTICLE_FROM_REG_DT}")
  command+=(--param "law_center_article_history=toRegDt=${LAWVM_KR_LAW_CENTER_ARTICLE_TO_REG_DT}")
elif (( needs_article_history )) && [[ -n "${LAWVM_KR_LAW_CENTER_ARTICLE_ID:-}" ]]; then
  command+=(--param "law_center_article_history=ID=${LAWVM_KR_LAW_CENTER_ARTICLE_ID}")
  command+=(--param "law_center_article_history=JO=${LAWVM_KR_LAW_CENTER_ARTICLE_JO}")
fi

if ! systemd-run --user --pipe -p MemoryMax=1G --working-directory="${ROOT_DIR}" true >/dev/null 2>&1; then
  echo "kr_acquisition_launch_blocked_systemd_user_bus_unavailable: refusing ungated heavy acquisition" >&2
  exit 2
fi

echo "kr_acquisition_launcher=systemd-run"
echo "kr_acquisition_memory_max=${MEMORY_MAX_GB}G"
echo "kr_acquisition_unit=${UNIT_NAME}.service"
echo "kr_acquisition_db=${DB_PATH}"
echo "kr_acquisition_lanes=${selected_lanes[*]}"
echo "kr_acquisition_retry_attempts=${RETRY_ATTEMPTS}"
echo "kr_acquisition_log=${LOG_PATH}"
systemd-run --user --unit="${UNIT_NAME}" --pipe -p "MemoryMax=${MEMORY_MAX_GB}G" \
  --working-directory="${ROOT_DIR}" "${command[@]}" >"${LOG_PATH}" 2>&1 &
echo "kr_acquisition_pid=$!"
