#!/usr/bin/env python3
import json
import sys
from pathlib import Path

from lawvm.uk_legislation.effects import (
    UKEffectsFeedAcquisitionError,
    fetch_effects_for_statute,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 scripts/uk_fetch_effects.py <statute_id>")
        sys.exit(1)

    statute_id = sys.argv[1]
    repo_root = REPO_ROOT
    dest_dir = repo_root / f"jurisdictions/uk/data/raw/effects/affected/{statute_id}"

    print(f"--- Fetching Effects Feed: {statute_id} ---")
    try:
        pages = fetch_effects_for_statute(statute_id, dest_dir)
    except UKEffectsFeedAcquisitionError as exc:
        print(json.dumps({"error": exc.failure.to_dict()}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
    print(f"Successfully fetched {pages} pages to {dest_dir}")

if __name__ == "__main__":
    main()
