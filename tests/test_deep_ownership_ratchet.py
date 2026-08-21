"""Declining baseline ratchet for deep ownership in core semantic carriers.

Fails only when the AST census finds **new** site_ids absent from the baseline.
Paid-down debt (fewer sites than baseline) is allowed without updating the
baseline; shrink the baseline when integrating a migration.

Categories include mutable nested field types, named mutable
``default_factory`` shapes, callback/lambda factories, and class-body shared
mutables. Existing bytes / named-factory gates must not be weakened or coerced.

Baseline: ``tests/data/deep_ownership_baseline.json``.
Scanner: ``scripts/inventory_deep_ownership.py``.
"""

import argparse
import json
from pathlib import Path
from typing import cast

import pytest

from scripts.inventory_deep_ownership import build_report, scan_tree

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/deep_ownership_baseline.json"
_SCAN_ROOT = "src/lawvm/core"


def _load_baseline() -> dict[str, object]:
    assert _BASELINE_PATH.exists(), (
        "Missing deep-ownership baseline. Generate with "
        "`uv run python tests/test_deep_ownership_ratchet.py --update-baseline`."
    )
    return json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))


def _current_site_ids() -> set[str]:
    sites, parse_failures = scan_tree(_REPO_ROOT, _SCAN_ROOT)
    assert parse_failures == [], parse_failures
    report = build_report(
        sites,
        root=_REPO_ROOT,
        scan_root=_SCAN_ROOT,
        parse_failures=parse_failures,
    )
    rows = report["sites"]
    assert isinstance(rows, list)
    typed_rows = cast(list[dict[str, object]], [row for row in rows if isinstance(row, dict)])
    return {str(row["site_id"]) for row in typed_rows}


class TestDeepOwnershipRatchet:
    def test_no_new_deep_ownership_sites_in_core(self) -> None:
        baseline = _load_baseline()
        allowed = baseline["site_ids"]
        assert isinstance(allowed, list)
        allowed_set = {str(site_id) for site_id in allowed}
        current = _current_site_ids()
        new_sites = sorted(current - allowed_set)
        if new_sites:
            sample = "\n".join(f"  - {site_id}" for site_id in new_sites[:20])
            extra = ""
            if len(new_sites) > 20:
                extra = f"\n  ... and {len(new_sites) - 20} more"
            pytest.fail(
                "New deep-ownership sites detected in src/lawvm/core "
                f"({len(new_sites)} not in baseline):\n{sample}{extra}\n\n"
                "Fix the carrier or update the baseline only after banking an "
                "exact exception in "
            )

    def test_baseline_category_totals_are_not_stale_high(self) -> None:
        """Baseline by_category is informational; current count must not exceed it."""
        baseline = _load_baseline()
        by_category = baseline["by_category"]
        assert isinstance(by_category, dict)
        sites, parse_failures = scan_tree(_REPO_ROOT, _SCAN_ROOT)
        assert parse_failures == []
        report = build_report(
            sites,
            root=_REPO_ROOT,
            scan_root=_SCAN_ROOT,
            parse_failures=parse_failures,
        )
        current_counts_raw = report["by_category"]
        assert isinstance(current_counts_raw, dict)
        current_counts = cast(dict[str, int], current_counts_raw)
        for category, baseline_count in by_category.items():
            if not isinstance(baseline_count, int):
                continue
            current_count = current_counts.get(str(category), 0)
            assert current_count <= baseline_count, (
                f"Category {category} grew from baseline {baseline_count} to {current_count}"
            )


def _update_baseline() -> None:
    sites, parse_failures = scan_tree(_REPO_ROOT, _SCAN_ROOT)
    if parse_failures:
        raise SystemExit(f"Parse failures: {parse_failures}")
    report = build_report(
        sites,
        root=_REPO_ROOT,
        scan_root=_SCAN_ROOT,
        parse_failures=parse_failures,
    )
    rows = report["sites"]
    assert isinstance(rows, list)
    typed_rows = cast(list[dict[str, object]], [row for row in rows if isinstance(row, dict)])
    site_ids = sorted(str(row["site_id"]) for row in typed_rows)
    baseline = {
        "_doc": (
            "Deep-ownership declining baseline for src/lawvm/core carriers "
            "(dataclass mutable nested/factory gates + "
            "callback_default_factory + class_body_mutable_default + "
            "buffer_alias_field_type). site_ids may only shrink. Owned "
            "immutable bytes are not debt (PY-121); live buffer aliases "
            "(bytearray/memoryview/mmap/array.array) are. Regenerate: "
            "PYTHONPATH=. uv run python "
            "tests/test_deep_ownership_ratchet.py --update-baseline"
        ),
        "scan_root": _SCAN_ROOT,
        "total_sites": len(site_ids),
        "by_category": report["by_category"],
        "site_ids": site_ids,
    }
    _BASELINE_PATH.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(site_ids)} site_ids to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit(
            "Usage: uv run python tests/test_deep_ownership_ratchet.py --update-baseline"
        )
