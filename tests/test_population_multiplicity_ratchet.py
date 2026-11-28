"""LP-3 hard teeth for high-confidence population/multiplicity families.

Enforced in ``src/lawvm/core`` only (hard-zero, no bank):

* ``non_strict_zip`` — claimed correspondence must use ``zip(..., strict=True)``
* ``dict_zip_mapping`` — ``dict(zip(...))`` collapses duplicate keys silently
* ``equal_rank_sort/selection_incomplete_key`` — ``sorted(...)[0]/[-1]`` or
  ``next(iter(sorted(...)))`` as winner selection with an incomplete key

Scanner: ``scripts/population_multiplicity_census.py`` (``--check``).
Broader census families stay observation-only.
"""

import ast
import functools
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.population_multiplicity_census import (  # noqa: E402
    HARD_ZERO_CORE_FAMILIES,
    HARD_ZERO_CORE_SUBFAMILIES,
    CensusSite,
    _PopulationCensusVisitor,
    _is_hard_zero_site,
    _iter_fi_apply_files,
    _scan_file,
    format_hard_zero_failure,
)
from scripts.population_multiplicity_census import (  # noqa: E402
    core_hard_zero_sites as _scan_core_hard_zero_sites,
)
import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_population_multiplicity_ratchet")


@functools.cache
def _core_hard_zero_sites_once() -> tuple[CensusSite, ...]:
    return tuple(_scan_core_hard_zero_sites())


def core_hard_zero_sites() -> list[CensusSite]:
    return list(_core_hard_zero_sites_once())


def _sites(source: str, *, path: str = "synthetic.py") -> list[CensusSite]:
    tree = ast.parse(source)
    visitor = _PopulationCensusVisitor(path, source.splitlines())
    visitor.visit(tree)
    return list(visitor.sites)


class TestLp3HardZeroCoreFamilies:
    def test_hard_zero_vocabulary_is_exact(self) -> None:
        assert HARD_ZERO_CORE_FAMILIES == frozenset(
            {
                "non_strict_zip",
                "dict_zip_mapping",
                "bool_literal_subscript",
                "custom_index_protocol",
            }
        )
        assert HARD_ZERO_CORE_SUBFAMILIES == frozenset(
            {("equal_rank_sort", "selection_incomplete_key")}
        )

    def test_core_hard_zero_families_are_clear(self) -> None:
        violations = core_hard_zero_sites()
        assert violations == [], format_hard_zero_failure(violations)

    def test_check_cli_exits_zero(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(_REPO_ROOT / "scripts/population_multiplicity_census.py"),
                "--check",
                "--no-fi-apply",
            ],
            cwd=_REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "hard-zero check: CLEAR" in proc.stdout


class TestLp3SyntheticFalsifiers:
    def test_default_zip_is_non_strict_hit(self) -> None:
        hits = [
            site
            for site in _sites("def pair(a, b):\n    return list(zip(a, b))\n")
            if site.family == "non_strict_zip"
        ]
        assert len(hits) == 1
        assert hits[0].subfamily == "default_non_strict"

    def test_explicit_strict_false_is_non_strict_hit(self) -> None:
        hits = [
            site
            for site in _sites(
                "def pair(a, b):\n    return list(zip(a, b, strict=False))\n"
            )
            if site.family == "non_strict_zip"
        ]
        assert len(hits) == 1
        assert hits[0].subfamily == "explicit_strict_false"

    def test_strict_true_zip_is_negative(self) -> None:
        hits = [
            site
            for site in _sites(
                "def pair(a, b):\n    return list(zip(a, b, strict=True))\n"
            )
            if site.family == "non_strict_zip"
        ]
        assert hits == []

    def test_dict_zip_is_mapping_hit(self) -> None:
        hits = [
            site
            for site in _sites("m = dict(zip(keys, values))\n")
            if site.family == "dict_zip_mapping"
        ]
        assert len(hits) == 1
        assert hits[0].subfamily == "dict_zip"

    def test_dict_zip_strict_still_flags_mapping_collapse(self) -> None:
        """Length-safe zip does not own duplicate-key disposition."""
        rows = _sites("m = dict(zip(keys, values, strict=True))\n")
        assert [site for site in rows if site.family == "dict_zip_mapping"]
        assert [site for site in rows if site.family == "non_strict_zip"] == []

    def test_sorted_selection_incomplete_key_is_hard_zero_hit(self) -> None:
        hits = [
            site
            for site in _sites("winner = sorted(items)[0]\n")
            if site.subfamily == "selection_incomplete_key"
        ]
        assert len(hits) == 1
        assert hits[0].family == "equal_rank_sort"
        assert _is_hard_zero_site(hits[0])

    def test_sorted_selection_with_composite_key_is_negative(self) -> None:
        hits = [
            site
            for site in _sites(
                "winner = sorted(items, key=lambda x: (x.rank, x.id))[0]\n"
            )
            if site.subfamily == "selection_incomplete_key"
        ]
        assert hits == []

    def test_plain_sorted_without_selection_is_not_hard_zero(self) -> None:
        """Ordinary sorted(...) stays observation — not every sorted is a tooth."""
        rows = _sites("ordered = sorted(items, key=lambda x: x.rank)\n")
        hard = [site for site in rows if _is_hard_zero_site(site)]
        assert hard == []
        assert any(site.family == "equal_rank_sort" for site in rows)

    def test_min_selection_is_negative_for_sorted_tooth(self) -> None:
        rows = _sites("winner = min(items)\n")
        assert [site for site in rows if site.subfamily == "selection_incomplete_key"] == []

    def test_injected_site_is_classified_hard_zero(self) -> None:
        """Guard-liveness: detector classifies a violating site into a hard-zero family."""
        hits = _sites(
            "def pair(a, b):\n    return list(zip(a, b))\n",
            path="injected.py",
        )
        hard = [site for site in hits if _is_hard_zero_site(site)]
        assert hard
        assert "non_strict_zip" in format_hard_zero_failure(hard)

    def test_observation_families_remain_outside_hard_zero(self) -> None:
        """Broad set conversion / incomplete-key sorts stay inventory — not this tooth."""
        assert "equal_rank_sort" not in HARD_ZERO_CORE_FAMILIES
        assert "population_dedup" not in HARD_ZERO_CORE_FAMILIES
        assert "population_first_last_subscript" not in HARD_ZERO_CORE_FAMILIES
        assert core_hard_zero_sites() == []
        timeline = _REPO_ROOT / "src/lawvm/core/timeline.py"
        observation = [
            site
            for site in _scan_file(timeline, _REPO_ROOT)
            if site.family
            in {
                "equal_rank_sort",
                "population_dedup",
                "dict_comp_mapping",
                "population_first_last_subscript",
            }
        ]
        assert observation, "expected residual observation families in timeline.py"

    def test_bool_literal_subscript_is_hard_zero_hit(self) -> None:
        hits = [
            site
            for site in _sites("winner = seq[True]\n")
            if site.family == "bool_literal_subscript"
        ]
        assert len(hits) == 1
        assert _is_hard_zero_site(hits[0])

    def test_literal_bool_type_subscript_is_not_a_hit(self) -> None:
        text = (
            "from typing import Literal\n"
            "x: Literal[True]\n"
            "y: typing.Literal[False]\n"
        )
        assert [
            site for site in _sites(text) if site.family == "bool_literal_subscript"
        ] == []

    def test_custom_index_protocol_is_hard_zero_hit(self) -> None:
        hits = [
            site
            for site in _sites(
                "class Carrier:\n    def __index__(self):\n        return 0\n"
            )
            if site.family == "custom_index_protocol"
        ]
        assert len(hits) == 1
        assert _is_hard_zero_site(hits[0])

    def test_structural_list_index_is_not_population_first_last(self) -> None:
        """Owner-aware: ordinary parts[0] / children[0] must not join the census."""
        rows = _sites(
            "def head(parts, children):\n    return parts[0], children[0]\n"
        )
        assert [
            site for site in rows if site.family == "population_first_last_subscript"
        ] == []


def test_fi_apply_zip_mapping_residues_are_paid() -> None:
    """FI apply-cone non_strict_zip / dict_zip_mapping paid down (not banked)."""
    assert core_hard_zero_sites() == []
    fi_hits: list[str] = []
    for path in _iter_fi_apply_files():
        for site in _scan_file(path, _REPO_ROOT):
            if site.family in {"non_strict_zip", "dict_zip_mapping"}:
                fi_hits.append(f"{site.path}:{site.line} [{site.family}/{site.subfamily}]")
    assert fi_hits == [], "FI apply zip/mapping residues:\n" + "\n".join(fi_hits)
