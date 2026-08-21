"""LP-3 hard teeth for high-confidence population/multiplicity families.

Enforced in ``src/lawvm/core`` only (hard-zero, no bank):

* ``non_strict_zip`` — claimed correspondence must use ``zip(..., strict=True)``
* ``dict_zip_mapping`` — ``dict(zip(...))`` collapses duplicate keys silently

Scanner: ``scripts/population_multiplicity_census.py`` (``--check``).
Broader census families stay observation-only; FI apply residues are not
rewritten here.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.population_multiplicity_census import (  # noqa: E402
    HARD_ZERO_CORE_FAMILIES,
    CensusSite,
    _PopulationCensusVisitor,
    _scan_file,
    core_hard_zero_sites,
    format_hard_zero_failure,
)


def _sites(source: str, *, path: str = "synthetic.py") -> list[CensusSite]:
    tree = ast.parse(source)
    visitor = _PopulationCensusVisitor(path, source.splitlines())
    visitor.visit(tree)
    return list(visitor.sites)


class TestLp3HardZeroCoreFamilies:
    def test_hard_zero_vocabulary_is_exact(self) -> None:
        assert HARD_ZERO_CORE_FAMILIES == frozenset(
            {"non_strict_zip", "dict_zip_mapping"}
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

    def test_injected_site_is_classified_hard_zero(self) -> None:
        """Guard-liveness: detector classifies a violating site into a hard-zero family."""
        hits = _sites(
            "def pair(a, b):\n    return list(zip(a, b))\n",
            path="injected.py",
        )
        hard = [site for site in hits if site.family in HARD_ZERO_CORE_FAMILIES]
        assert hard
        assert "non_strict_zip" in format_hard_zero_failure(hard)

    def test_observation_families_remain_outside_hard_zero(self) -> None:
        """Equal-rank / broad set conversion stay inventory — not this tooth."""
        assert "equal_rank_sort" not in HARD_ZERO_CORE_FAMILIES
        assert "population_dedup" not in HARD_ZERO_CORE_FAMILIES
        assert core_hard_zero_sites() == []
        timeline = _REPO_ROOT / "src/lawvm/core/timeline.py"
        observation = [
            site
            for site in _scan_file(timeline, _REPO_ROOT)
            if site.family
            in {"equal_rank_sort", "population_dedup", "dict_comp_mapping"}
        ]
        assert observation, "expected residual observation families in timeline.py"


def test_hard_zero_does_not_require_fi_rewrite() -> None:
    """FI apply may still carry windowed residues; core teeth ignore them."""
    assert core_hard_zero_sites() == []
    fi_replay = _REPO_ROOT / "src/lawvm/finland/replay_products.py"
    fi_hits = [
        site
        for site in _scan_file(fi_replay, _REPO_ROOT)
        if site.family == "non_strict_zip"
    ]
    # Intentional consecutive-window zip(..., strict=False); not rewritten here.
    assert fi_hits
