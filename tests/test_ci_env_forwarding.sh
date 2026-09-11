#!/usr/bin/env bash
# Shell-level contract test for the ci.sh scoped re-exec environment.
set -euo pipefail

forwarding_contract() {
repo_root="$(git rev-parse --show-toplevel)"
test_root="$(mktemp -d "${TMPDIR:-/tmp}/lawvm-ci-env.XXXXXX")"
trap 'rm -rf "$test_root"' EXIT
capture_path="$test_root/forwarded.env"
fake_bin="$test_root/bin"
mkdir -p "$fake_bin"

cat > "$fake_bin/systemd-run" <<'FAKE_SYSTEMD_RUN'
#!/usr/bin/env bash
set -euo pipefail
if [[ " $* " != *" --wait "* ]]; then
    exit 0
fi
capture="${LAWVM_CI_ENV_CAPTURE:?}"
found_env=0
: > "$capture"
for argument in "$@"; do
    if [[ "$found_env" -eq 1 ]]; then
        if [[ "$argument" == /bin/bash ]]; then
            break
        fi
        printf '%s\n' "$argument" >> "$capture"
    elif [[ "$argument" == env ]]; then
        found_env=1
    fi
done
FAKE_SYSTEMD_RUN
chmod +x "$fake_bin/systemd-run"

env \
    "PATH=$fake_bin:${PATH}" \
    "LAWVM_CI_ENV_CAPTURE=$capture_path" \
    LAWVM_CI_PARALLEL_SHARDS=2 \
    LAWVM_CI_AFFECTED_MODE=conservative \
    LAWVM_CI_TIMING_JSONL=.tmp/ci-test.jsonl \
    LAWVM_CI_TIMING_HISTORY_JSONL=.tmp/ci-history.jsonl \
    LAWVM_CI_TIMING_RUN_ID=forwarding-test \
    LAWVM_PYTEST_WORKERS=3 \
    UNRELATED_CI_SENTINEL=must-not-cross \
    bash "$repo_root/scripts/ci.sh" --shard norway

grep -Fx 'LAWVM_CI_PARALLEL_SHARDS=2' "$capture_path"
grep -Fx 'LAWVM_CI_AFFECTED_MODE=conservative' "$capture_path"
grep -Fx 'LAWVM_CI_TIMING_JSONL=.tmp/ci-test.jsonl' "$capture_path"
grep -Fx 'LAWVM_CI_TIMING_HISTORY_JSONL=.tmp/ci-history.jsonl' "$capture_path"
grep -Fx 'LAWVM_CI_TIMING_RUN_ID=forwarding-test' "$capture_path"
grep -Fx 'LAWVM_PYTEST_WORKERS=3' "$capture_path"
grep -Fx 'LAWVM_CI_MEMCAP=16G' "$capture_path"
grep -Fx 'LAWVM_CI_SYSTEMD_SCOPE=16G' "$capture_path"
if grep -q 'UNRELATED_CI_SENTINEL' "$capture_path"; then
    echo "unrelated environment leaked into ci.sh scope" >&2
    exit 1
fi

echo "ci.sh forwards LAWVM_CI_* and LAWVM_PYTEST_* variables"

default_capture="$test_root/default.env"
env \
    "PATH=$fake_bin:${PATH}" \
    "LAWVM_CI_ENV_CAPTURE=$default_capture" \
    bash "$repo_root/scripts/ci.sh" --shard norway
grep -Fx 'LAWVM_CI_PARALLEL_SHARDS=4' "$default_capture"
echo "ci.sh defaults LAWVM_CI_PARALLEL_SHARDS=4 when unset"
}

forwarding_contract
