#!/usr/bin/env bash
# Run or inspect LawVM pytest shards.
#
# Usage:
#   ./scripts/test_shard.sh list
#   ./scripts/test_shard.sh validate
#   ./scripts/test_shard.sh files norway
#   ./scripts/test_shard.sh plan norway --json
#   ./scripts/test_shard.sh collection-manifest --write
#   ./scripts/test_shard.sh collection-manifest
#   ./scripts/test_shard.sh affected src/lawvm/finland/frontend_compile.py
#   ./scripts/test_shard.sh run norway
#   LAWVM_CI_MEMCAP=8G ./scripts/test_shard.sh run-batch --max-parallel 2 norway sweden
#   LAWVM_PYTEST_ASSERT_MODE=plain ./scripts/test_shard.sh run norway  # opt-in fast collection; weaker failure detail
#   ./scripts/test_shard.sh run --timing-jsonl .tmp/shard-timings.jsonl norway
#   ./scripts/test_shard.sh run norway -- -k action_family

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
uv run python scripts/test_shard.py "$@"
