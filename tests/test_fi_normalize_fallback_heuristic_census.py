"""Track title-recovery firings and the absence of retired clause guesses in compiled operations."""

import os
from pathlib import Path

import pytest

from lawvm.finland.normalize_fallback_heuristic_census import (
    HEURISTIC_TAGS,
    JOHTO_FALLBACK_TAG,
    TITLE_FALLBACK_TAG,
    _scan_one,
)

# ---------------------------------------------------------------------------
# Historical replay population that emitted guessed operations at f5843e95.
HISTORICAL_JOHTO_STATUTES = (
    "1734/4-000",
    "1868/31-000",
    "1889/39-001",
    "1895/37-001",
    "1919/94-001",
    "1942/747",
    "1943/662",
    "1947/328",
    "1956/347",
    "1956/594",
    "1956/72",
    "1958/299",
    "1958/370",
    "1958/482",
    "1959/266",
    "1961/264",
    "1961/395",
    "1961/404",
    "1962/134",
    "1965/490",
    "1966/280",
    "1968/360",
    "1969/521",
    "1973/272",
    "1974/16",
    "1977/122",
    "1977/73",
    "1978/38",
    "1979/1062",
    "1979/129",
    "1980/669",
    "1987/1203",
    "1988/694",
    "1988/695",
    "1989/495",
    "1989/819",
    "1990/650",
    "1991/206",
    "1991/800",
    "1992/705",
    "1993/1187",
    "1993/130",
    "1993/1501",
    "1993/1607",
    "1993/47",
    "1994/1143",
    "1994/1396",
    "1994/383",
    "1994/763",
    "1995/241",
    "1997/1412",
    "1999/48",
    "2000/808",
    "2002/1192",
    "2002/1290",
    "2005/768",
    "2006/44",
    "2008/878",
    "2009/1169",
    "2013/870",
    "2014/122",
    "2017/320",
    "2017/884",
)

#: title-only fallback: each load-bearing statute recovers exactly one
#: chapter/part/section repeal op visible only in the amendment title.
TITLE_LOAD_BEARING: dict[str, int] = {
    "1961/368": 1,
    "1969/152": 1,
    "1982/1116": 1,
    "1990/845": 1,
    "1991/1725": 1,
    "1993/1607": 1,
    "1994/750": 1,
    "1994/856": 1,
    "1996/1118": 1,
    "1998/745": 1,
    "2004/1338": 1,
    "2006/1401": 1,
    "2023/380": 1,
}

TITLE_STATUTES_BASELINE = len(TITLE_LOAD_BEARING)
TITLE_OPS_BASELINE = sum(TITLE_LOAD_BEARING.values())

# ---------------------------------------------------------------------------
# Registry / shape (corpus-free, always run)
# ---------------------------------------------------------------------------
def test_tag_set_is_closed() -> None:
    assert HEURISTIC_TAGS == (JOHTO_FALLBACK_TAG, TITLE_FALLBACK_TAG)
    assert len(set(HEURISTIC_TAGS)) == 2


def test_pinned_baselines_well_formed() -> None:
    assert all(c >= 1 for c in TITLE_LOAD_BEARING.values())
    assert TITLE_OPS_BASELINE == sum(TITLE_LOAD_BEARING.values())
    assert TITLE_STATUTES_BASELINE > 0


# ---------------------------------------------------------------------------
# Per-firing load-bearing guard (archive-gated)
# ---------------------------------------------------------------------------
def _canonical_corpus_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if root and (Path(root) / "data" / "finlex.farchive").exists():
        return True
    # Also accept a repo-local populated corpus (worktree symlink / main repo).
    here = Path(__file__).resolve().parents[1]
    return (here / "data" / "finlex.farchive").exists()


def _replay_tag_counts(sid: str) -> dict[str, int]:
    res = _scan_one(sid)
    if res is None:
        return {tag: 0 for tag in HEURISTIC_TAGS}
    return res[1]


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked",
)
@pytest.mark.slow
def test_no_compiled_johto_guesses_in_historical_replay_population() -> None:
    for sid in HISTORICAL_JOHTO_STATUTES:
        assert _replay_tag_counts(sid)[JOHTO_FALLBACK_TAG] == 0, sid


@pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked",
)
@pytest.mark.slow
def test_title_fallback_per_statute_load_bearing() -> None:
    """Every pinned title-fallback statute still emits its tagged ops."""
    drifted: list[str] = []
    for sid, expected in sorted(TITLE_LOAD_BEARING.items()):
        got = _replay_tag_counts(sid).get(TITLE_FALLBACK_TAG, 0)
        if got != expected:
            drifted.append(f"  {sid}: expected {expected} tagged ops, got {got}")
    assert not drifted, (
        "parse_ops_title_fallback load-bearing output drifted:\n"
        + "\n".join(drifted)
        + "\n\nRe-measure with the census and update TITLE_LOAD_BEARING:\n"
        "  uv run python -m lawvm.finland.normalize_fallback_heuristic_census --json"
    )
