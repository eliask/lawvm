"""P-05 / TASK-200 DETECTOR: population first/last + exact-int index falsifiers.

Owns the shrink-only ``population_first_last_subscript`` baseline and the
adversarial proof that ``bool`` / ``__index__`` objects must not pass
``admit_exact_int_index``. Hard-zero teeth for ``bool_literal_subscript`` and
``custom_index_protocol`` remain in ``test_population_multiplicity_ratchet.py``.

Scanner: ``scripts/population_multiplicity_census.py``.
Baseline: ``tests/data/population_first_last_subscript_baseline.json``.
"""

import functools
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.population_multiplicity_census import (  # noqa: E402
    OBSERVATION_SHRINK_FAMILIES,
    POPULATION_FIRST_LAST_BASELINE_PATH,
    admit_exact_int_index,
    population_first_last_site_keys as _scan_population_first_last_site_keys,
    write_population_first_last_baseline,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_population_first_last_subscript_ratchet")

_BASELINE_PATH = POPULATION_FIRST_LAST_BASELINE_PATH


@functools.cache
def _site_keys_once() -> tuple[str, ...]:
    return tuple(_scan_population_first_last_site_keys())


def population_first_last_site_keys() -> list[str]:
    return list(_site_keys_once())


def _load_baseline() -> dict[str, object]:
    assert _BASELINE_PATH.exists(), (
        f"Missing population first/last baseline at {_BASELINE_PATH}. Generate with "
        "`uv run python scripts/population_multiplicity_census.py "
        "--write-first-last-baseline`."
    )
    return json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))


def _baseline_keys(baseline: dict[str, object]) -> set[str]:
    raw = baseline["site_keys"]
    assert isinstance(raw, list)
    return {str(item) for item in raw}


class TestPopulationFirstLastShrinkRatchet:
    def test_observation_family_is_registered(self) -> None:
        assert "population_first_last_subscript" in OBSERVATION_SHRINK_FAMILIES

    def test_no_new_population_first_last_sites(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_keys(baseline)
        current = set(population_first_last_site_keys())
        new_sites = sorted(current - allowed)
        if new_sites:
            pytest.fail(
                "\n[P-05] NEW population_first_last_subscript site(s) in core:\n"
                + "\n".join(f"  {key}" for key in new_sites)
                + "\n\nOwner-aware first/last selection must shrink or stay flat; "
                "do not add silent candidates[0]/matches[-1]/ready.pop(0) without "
                "paying the site down or updating the baseline after review."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_keys(baseline)
        current = set(population_first_last_site_keys())
        removed = sorted(allowed - current)
        if removed:
            pytest.fail(
                "\n[P-05] Site key(s) DROPPED — lower the baseline:\n"
                + "\n".join(f"  {key}" for key in removed)
                + "\n\n  uv run python scripts/population_multiplicity_census.py "
                "--write-first-last-baseline"
            )

    def test_baseline_count_matches_keys(self) -> None:
        baseline = _load_baseline()
        keys = _baseline_keys(baseline)
        count = baseline["site_count"]
        assert isinstance(count, int)
        assert count == len(keys)
        assert len(population_first_last_site_keys()) <= count


class TestAdmitExactIntIndexFalsifier:
    """Adversarial: Python accepts bool/__index__ at seq[i]; admission must not."""

    def test_exact_int_is_admitted(self) -> None:
        assert admit_exact_int_index(0) == 0
        assert admit_exact_int_index(-1) == -1

    def test_bool_is_rejected_even_though_seq_subscript_accepts_it(self) -> None:
        seq = ["first", "second"]
        assert seq[True] == "second"  # Python coerces bool→int
        with pytest.raises(TypeError, match="type\\(index\\) is int"):
            admit_exact_int_index(True)
        with pytest.raises(TypeError, match="type\\(index\\) is int"):
            admit_exact_int_index(False)

    def test_custom_index_object_is_rejected_even_though_seq_accepts_it(self) -> None:
        class Indexish:
            def __index__(self) -> int:
                return 0

        seq = ["only"]
        assert seq[Indexish()] == "only"  # Python __index__ protocol
        with pytest.raises(TypeError, match="__index__"):
            admit_exact_int_index(Indexish())


def _update_baseline() -> None:
    payload = write_population_first_last_baseline()
    print(f"wrote {_BASELINE_PATH} (site_count={payload['site_count']})")


if __name__ == "__main__":
    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(population_first_last_site_keys(), indent=2))
