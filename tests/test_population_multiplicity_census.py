"""Detector fixtures for the LP-3 population/multiplicity census scanner.

Precision tests for synthetic +/- fixtures. Hard-zero enforcement for the
promoted core families lives in ``tests/test_population_multiplicity_ratchet.py``.
"""

import ast
from pathlib import Path

from scripts.population_multiplicity_census import FAMILIES, _PopulationCensusVisitor, _scan_file


def _sites(source: str, *, path: str = "synthetic.py") -> list[dict[str, object]]:
    tree = ast.parse(source)
    visitor = _PopulationCensusVisitor(path, source.splitlines())
    visitor.visit(tree)
    return [
        {
            "family": site.family,
            "subfamily": site.subfamily,
            "line": site.line,
            "detail": site.detail,
        }
        for site in visitor.sites
    ]


def test_lp3_families_are_closed_vocabulary() -> None:
    assert "non_strict_zip" in FAMILIES
    assert "population_dedup" in FAMILIES
    assert len(FAMILIES) == 6


def test_non_strict_zip_positive_and_strict_zip_negative() -> None:
    positive = _sites(
        """
def pair_walk(a, b):
    return list(zip(a, b))

def explicit_non_strict(a, b):
    return list(zip(a, b, strict=False))
"""
    )
    zip_hits = [row for row in positive if row["family"] == "non_strict_zip"]
    assert len(zip_hits) == 2
    assert {row["subfamily"] for row in zip_hits} == {"default_non_strict", "explicit_strict_false"}

    negative = _sites(
        """
def ok_pairs(a, b):
    return list(zip(a, b, strict=True))
"""
    )
    assert [row for row in negative if row["family"] == "non_strict_zip"] == []


def test_dict_zip_mapping_positive() -> None:
    rows = _sites("mapping = dict(zip(keys, values))\n")
    hits = [row for row in rows if row["family"] == "dict_zip_mapping"]
    assert len(hits) == 1
    assert hits[0]["subfamily"] == "dict_zip"


def test_sorted_selection_incomplete_key_positive_and_composite_negative() -> None:
    positive = _sites("winner = sorted(items)[0]\n")
    hits = [row for row in positive if row["subfamily"] == "selection_incomplete_key"]
    assert len(hits) == 1
    assert hits[0]["family"] == "equal_rank_sort"

    next_hits = _sites("winner = next(iter(sorted(items, key=lambda x: x.rank)))\n")
    assert [
        row for row in next_hits if row["subfamily"] == "selection_incomplete_key"
    ]

    negative = _sites("winner = sorted(items, key=lambda x: (x.rank, x.id))[0]\n")
    assert [
        row for row in negative if row["subfamily"] == "selection_incomplete_key"
    ] == []


def test_duplicate_guard_is_observed_not_conflated_with_dedup_collapse() -> None:
    rows = _sites(
        """
def guard(ids):
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate")
"""
    )
    guards = [row for row in rows if row["subfamily"] == "duplicate_guard"]
    assert len(guards) == 1


def test_scan_file_returns_empty_on_syntax_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("def oops(:\n", encoding="utf-8")
    assert _scan_file(bad, tmp_path) == []


def test_run_census_on_empty_tree_is_deterministic(tmp_path: Path) -> None:
    core = tmp_path / "src" / "lawvm" / "core"
    core.mkdir(parents=True)
    (core / "empty.py").write_text("X = 1\n", encoding="utf-8")
    rows = _scan_file(core / "empty.py", tmp_path)
    assert isinstance(rows, list)


def test_core_has_no_explicit_non_strict_zip() -> None:
    """Declining ratchet: core semantic zip must not use explicit strict=False."""
    repo_root = Path(__file__).resolve().parents[1]
    core_root = repo_root / "src" / "lawvm" / "core"
    violations: list[str] = []
    for path in sorted(core_root.rglob("*.py")):
        for site in _scan_file(path, repo_root):
            if site.family != "non_strict_zip" or site.subfamily != "explicit_strict_false":
                continue
            violations.append(f"{site.path}:{site.line}")
    assert violations == [], "explicit zip(..., strict=False) in core:\n" + "\n".join(violations)


def test_lazy_semantic_generator_flags_public_yield_not_private() -> None:
    rows = _sites(
        """
def _private_walk():
    yield 1

def public_walk():
    yield 2
"""
    )
    lazy = [row for row in rows if row["family"] == "lazy_semantic_generator"]
    assert len(lazy) == 1
    detail = lazy[0]["detail"]
    assert isinstance(detail, str)
    assert detail.startswith("public public_walk")
