#!/usr/bin/env bash
# Shell-level contract test for the ci.sh scoped re-exec environment.
set -euo pipefail

forwarding_contract() {
repo_root="$(git rev-parse --show-toplevel)"
test_root="$(mktemp -d "${TMPDIR:-/tmp}/lawvm-ci-env.XXXXXX")"
trap 'rm -rf "$test_root"' EXIT
capture_path="$test_root/forwarded.env"
args_capture_path="$test_root/systemd-run.argv"
fake_bin="$test_root/bin"
mkdir -p "$fake_bin"

cat > "$fake_bin/systemd-run" <<'FAKE_SYSTEMD_RUN'
#!/usr/bin/env bash
set -euo pipefail
if [[ " $* " != *" --wait "* ]]; then
    exit 0
fi
capture="${LAWVM_CI_ENV_CAPTURE:?}"
args_capture="${LAWVM_CI_ARGS_CAPTURE:?}"
found_env=0
: > "$capture"
printf '%s\n' "$@" > "$args_capture"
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
    -i \
    "PATH=$fake_bin:${PATH:-/usr/local/bin:/usr/bin:/bin}" \
    "LAWVM_CI_ENV_CAPTURE=$capture_path" \
    "LAWVM_CI_ARGS_CAPTURE=$args_capture_path" \
    LAWVM_CI_MEMCAP=16G \
    LAWVM_CI_SYSTEMD_SCOPE=32G \
    LAWVM_CI_PARALLEL_SHARDS=2 \
    LAWVM_CI_AFFECTED_MODE=conservative \
    LAWVM_CI_TIMING_JSONL=.tmp/ci-test.jsonl \
    LAWVM_CI_TIMING_HISTORY_JSONL=.tmp/ci-history.jsonl \
    LAWVM_CI_TIMING_RUN_ID=forwarding-test \
    LAWVM_PYTEST_WORKERS=3 \
    UV_NO_SYNC=1 \
    UV_OFFLINE=1 \
    UV_LOCKED=1 \
    "UV_PROJECT_ENVIRONMENT=$test_root/PRIMARY project/.venv" \
    "PYTHONPATH=$test_root/candidate source/src:$test_root/PRIMARY project/site-packages" \
    UV_INDEX=https://private.invalid/simple \
    UV_INDEX_URL=https://private.invalid/legacy-simple \
    UV_EXTRA_INDEX_URL=https://private.invalid/extra \
    UV_AUTH_TOKEN=credential-sentinel \
    UV_CUSTOM_OPTION=must-not-cross \
    PIP_INDEX_URL=https://private.invalid/pip-simple \
    PYPI_TOKEN=credential-sentinel \
    GITHUB_TOKEN=credential-sentinel \
    AWS_SECRET_ACCESS_KEY=credential-sentinel \
    UNRELATED_CI_SENTINEL=must-not-cross \
    bash "$repo_root/scripts/ci.sh" --shard norway

grep -Fx 'LAWVM_CI_PARALLEL_SHARDS=2' "$capture_path"
grep -Fx 'LAWVM_CI_AFFECTED_MODE=conservative' "$capture_path"
grep -Fx 'LAWVM_CI_TIMING_JSONL=.tmp/ci-test.jsonl' "$capture_path"
grep -Fx 'LAWVM_CI_TIMING_HISTORY_JSONL=.tmp/ci-history.jsonl' "$capture_path"
grep -Fx 'LAWVM_CI_TIMING_RUN_ID=forwarding-test' "$capture_path"
grep -Fx 'LAWVM_PYTEST_WORKERS=3' "$capture_path"
grep -Fx 'UV_NO_SYNC=1' "$capture_path"
grep -Fx 'UV_OFFLINE=1' "$capture_path"
grep -Fx 'UV_LOCKED=1' "$capture_path"
grep -Fx "UV_PROJECT_ENVIRONMENT=$test_root/PRIMARY project/.venv" "$capture_path"
grep -Fx "PYTHONPATH=$test_root/candidate source/src:$test_root/PRIMARY project/site-packages" "$capture_path"
grep -Fx 'LAWVM_CI_MEMCAP=16G' "$capture_path"
grep -Fx 'LAWVM_CI_SYSTEMD_SCOPE=16G' "$capture_path"
for expected_argument in \
    --user \
    --wait \
    --collect \
    --pipe \
    --property=MemoryMax=16G \
    --property=MemoryHigh=14G \
    --property=MemorySwapMax=2G \
    --property=TasksMax=1024; do
    grep -Fx -- "$expected_argument" "$args_capture_path"
done
if grep -Eq '^(UV_(INDEX|INDEX_URL|EXTRA_INDEX_URL|AUTH_TOKEN|CUSTOM_OPTION)|PIP_INDEX_URL|PYPI_TOKEN|GITHUB_TOKEN|AWS_SECRET_ACCESS_KEY|UNRELATED_CI_SENTINEL)=' "$capture_path"; then
    echo "unapproved environment leaked into ci.sh scope" >&2
    exit 1
fi

echo "ci.sh forwards selected CI knobs and explicit execution controls"

default_capture="$test_root/default.env"
env \
    -i \
    "PATH=$fake_bin:${PATH:-/usr/local/bin:/usr/bin:/bin}" \
    "LAWVM_CI_ENV_CAPTURE=$default_capture" \
    "LAWVM_CI_ARGS_CAPTURE=$args_capture_path" \
    bash "$repo_root/scripts/ci.sh" --shard norway
grep -Fx 'LAWVM_CI_PARALLEL_SHARDS=4' "$default_capture"
grep -Fx 'LAWVM_CI_MEMCAP=32G' "$default_capture"
grep -Fx 'LAWVM_CI_SYSTEMD_SCOPE=32G' "$default_capture"
grep -Fx -- '--property=MemoryMax=32G' "$args_capture_path"
grep -Fx -- '--property=MemoryHigh=28G' "$args_capture_path"
grep -Fx -- '--property=MemorySwapMax=2G' "$args_capture_path"
grep -Fx -- '--property=TasksMax=1024' "$args_capture_path"
if grep -Eq '^(UV_|PYTHONPATH=)' "$default_capture"; then
    echo "unset execution controls were invented in ci.sh scope" >&2
    exit 1
fi
echo "ci.sh defaults LAWVM_CI_PARALLEL_SHARDS=4 when unset"
}

forwarding_contract
