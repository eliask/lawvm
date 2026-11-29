"""Decorator-cache curtain (PY-320).

Scanner: ``scripts/inventory_semantic_decorator_caches.py``.

A decorator cache in core+substrate must be a bounded pure scalar memo; every
other decorator cache fails the gate, and ``cached_property`` and parse
failures are hard zero. Every conforming memo is covered by the shared
cold/warm parity test below.
"""

import importlib
import re
from functools import cache
from pathlib import Path

import pytest

from scripts.inventory_semantic_decorator_caches import (
    DecoratorCacheHit,
    DecoratorCacheResidual,
    gate_failures,
    memo_hits,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_semantic_decorator_caches_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@cache
def _scan_repo():
    """Scan the tree once per test module."""
    return scan_tree(_REPO_ROOT)


def _scan(text: str, **modules: str) -> list[DecoratorCacheHit]:
    """Scan synthetic source; ``modules`` maps ``pkg_mod`` to ``pkg.mod`` source."""
    hits, residual = scan_source(
        rel_path="synthetic.py",
        module="synthetic",
        text=text,
        load_module=lambda name: modules.get(name.replace(".", "_")),
    )
    assert residual is None
    return hits


# Representative inputs for every bounded pure scalar memo in the live tree.
# ``test_memo_sample_list_matches_conforming_sites`` keeps this list equal to
# the set of predicate-passing sites.
_MEMO_SAMPLES: dict[str, tuple[tuple[object, ...], ...]] = {
    "lawvm.core.tree_ops:_norm": (("§ 12 a",), ("",), ("A-1 b",)),
    "lawvm.core.tree_ops:_label_order_family": (("12a",), ("b",), ("IV",), ("26_1",)),
    "lawvm.core.tree_ops:_default_sort_key": (
        ("5",),
        ("12b",),
        ("26_1",),
        ("3–5",),
        ("x",),
        (None,),
    ),
    "lawvm.core.tree_ops:_normalize_path": (
        ((("section", "1 a"), ("subsection", "2")),),
        ((),),
    ),
    "lawvm.core.regex_safety:_get_ic_pattern": (("Ab", re.IGNORECASE), ("ab", 0)),
}


class TestDecoratorCacheCurtain:
    def test_live_tree_passes_the_gate(self) -> None:
        hits, residuals = _scan_repo()
        failures = gate_failures(hits, residuals)
        assert failures == [], "\n".join(failures)
        assert memo_hits(hits), "scanner found no decorator caches; scope is broken"

    def test_memo_sample_list_matches_conforming_sites(self) -> None:
        hits, _residuals = _scan_repo()
        conforming = {f"{h.module}:{h.label}" for h in memo_hits(hits)}
        assert conforming == set(_MEMO_SAMPLES), (
            "Every bounded pure scalar memo needs cold/warm parity samples in "
            "_MEMO_SAMPLES (and only those): "
            f"missing={sorted(conforming - set(_MEMO_SAMPLES))} "
            f"extra={sorted(set(_MEMO_SAMPLES) - conforming)}"
        )

    @pytest.mark.parametrize("site", sorted(_MEMO_SAMPLES))
    def test_memo_cold_warm_parity(self, site: str) -> None:
        """A warm cache hit returns exactly what the uncached function computes."""
        module_name, _, function_name = site.partition(":")
        memo = getattr(importlib.import_module(module_name), function_name)
        memo.cache_clear()
        for args in _MEMO_SAMPLES[site]:
            cold = memo.__wrapped__(*args)
            first = memo(*args)
            warm = memo(*args)
            assert cold == first == warm, (site, args)
            assert type(cold) is type(warm), (site, args)
        assert memo.cache_info().hits >= len(_MEMO_SAMPLES[site])

    def test_non_conforming_site_fails_naming_site_and_clause(self) -> None:
        hit = DecoratorCacheHit(
            path="src/lawvm/core/example.py",
            module="lawvm.core.example",
            line=1,
            kind="lru_cache",
            label="_fresh",
            maxsize=128,
            typed=None,
            params=("x",),
            violations=("parameter 'x' is unannotated",),
        )
        assert gate_failures([hit], []) == [
            "src/lawvm/core/example.py:1 <module>:_fresh @lru_cache is not a "
            "bounded pure scalar memo (PY-320): parameter 'x' is unannotated"
        ]

    def test_cached_property_fails(self) -> None:
        hits = _scan(
            "from functools import cached_property\n"
            "class C:\n"
            "    @cached_property\n"
            "    def f(self) -> str:\n"
            "        return ''\n"
        )
        (failure,) = gate_failures(hits, [])
        assert "C:f @cached_property" in failure
        assert "cached_property is hard zero" in failure

    def test_parse_failure_fails(self) -> None:
        residual = DecoratorCacheResidual(
            kind="parse_failure", module="m", detail="bad", path="src/m.py"
        )
        assert gate_failures([], [residual]) == ["parse_failure src/m.py: bad"]

    def test_conforming_memo_passes(self) -> None:
        hits = _scan(
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "def f(s: str) -> str:\n"
            "    return s.lower()\n"
        )
        assert [h.violations for h in hits] == [()]
        assert gate_failures(hits, []) == []

    def test_get_ic_pattern_typed_separates_bool_from_int(self) -> None:
        """typed=True prevents True/1 key collision on flags."""
        from lawvm.core.regex_safety import _get_ic_pattern

        _get_ic_pattern.cache_clear()
        _get_ic_pattern("ab", True)  # type: ignore[arg-type]
        _get_ic_pattern("ab", 1)
        info = _get_ic_pattern.cache_info()
        assert info.misses >= 2
        assert info.currsize >= 2

    def test_stacked_cache_decorators_each_fail(self) -> None:
        source = (
            "from functools import lru_cache\n"
            "@lru_cache(maxsize=8)\n"
            "@lru_cache(maxsize=16)\n"
            "def f(x):\n"
            "    return x\n"
        )
        hits = _scan(source)
        assert len(hits) == 2
        assert all("stacked decorators" in hit.violations for hit in hits)
        assert len(gate_failures(hits, [])) == 2

    def test_qualified_owner_distinguishes_same_named_methods(self) -> None:
        source = (
            "from functools import cache\n"
            "class Left:\n"
            "    @cache\n"
            "    def f(self): return 1\n"
            "class Right:\n"
            "    @cache\n"
            "    def f(self): return 2\n"
        )
        hits = _scan(source)
        assert [hit.owner for hit in hits] == ["Left", "Right"]
        failures = gate_failures(hits, [])
        assert len(failures) == 2
        assert "Left:f" in failures[0] and "Right:f" in failures[1]


# ---------------------------------------------------------------------------
# Bounded pure scalar memo predicate: clean fixture and near misses
# ---------------------------------------------------------------------------

_PATHS_MODULE = (
    "from typing import TypeAlias\n"
    "TreePathStep: TypeAlias = tuple[str, str]\n"
    "TreePath: TypeAlias = tuple[TreePathStep, ...]\n"
)

_CLEAN_MEMOS = """\
import re
from enum import Enum
from functools import lru_cache
from typing import NamedTuple, TypeAlias

from pkg.paths import TreePath

_WORD_RE = re.compile(r"\\w+", re.IGNORECASE)
_PREFIX = "x"
Path: TypeAlias = TreePath
type Step = tuple[str, str]


class Kind(Enum):
    A = "a"


class Key(NamedTuple):
    number: int
    suffix: str


def _strip(s: str) -> str:
    return s.strip()


@lru_cache(maxsize=64)
def norm(s: str) -> str:
    return _PREFIX + _strip(s).lower()


@lru_cache(maxsize=64, typed=True)
def key(label: str | None, n: int, kind: Kind) -> Key:
    m = _WORD_RE.match(label or "")
    return Key(n, m.group(0) if m else kind.value)


@lru_cache(maxsize=64)
def steps(path: Path) -> tuple[Step, ...]:
    return tuple((k, norm(v)) for k, v in path)


@lru_cache(maxsize=8, typed=True)
def pattern(text: str, flags: int) -> re.Pattern[str]:
    return re.compile(re.escape(text), flags & re.IGNORECASE)
"""


def test_clean_memos_satisfy_the_predicate() -> None:
    hits = _scan(_CLEAN_MEMOS, pkg_paths=_PATHS_MODULE)
    assert {h.label: h.violations for h in hits} == {
        "norm": (),
        "key": (),
        "steps": (),
        "pattern": (),
    }


def test_unresolvable_imported_alias_is_not_admitted() -> None:
    hits = _scan(_CLEAN_MEMOS)  # pkg.paths source unavailable
    steps = next(h for h in hits if h.label == "steps")
    assert any("not a scalar key type" in v for v in steps.violations)


_HEADER = "import re\nfrom functools import lru_cache, cache\n"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("@lru_cache(maxsize=None)\ndef f(s: str) -> str:\n    return s\n", "maxsize"),
        ("@lru_cache(128)\ndef f(s: str) -> str:\n    return s\n", "maxsize"),
        ("@lru_cache\ndef f(s: str) -> str:\n    return s\n", "bare lru_cache"),
        ("@cache\ndef f(s: str) -> str:\n    return s\n", "functools.cache"),
        ("@lru_cache(maxsize=8)\ndef f(n: int) -> int:\n    return n\n", "typed=True"),
        (
            "@lru_cache(maxsize=8)\ndef f(p: tuple[int, ...]) -> int:\n    return len(p)\n",
            "typed=True",
        ),
        ("@lru_cache(maxsize=8)\ndef f(*parts: str) -> str:\n    return ''\n", "*args"),
        ("@lru_cache(maxsize=8)\ndef f(s) -> str:\n    return s\n", "unannotated"),
        ("@lru_cache(maxsize=8)\ndef f(b: bool) -> str:\n    return ''\n", "scalar key type"),
        ("@lru_cache(maxsize=8)\ndef f(x: float) -> str:\n    return ''\n", "scalar key type"),
        (
            "@lru_cache(maxsize=8)\ndef f(p: list[str]) -> str:\n    return ''\n",
            "scalar key type",
        ),
        (
            "@lru_cache(maxsize=8, typed=True)\n"
            "def f(p: tuple[str, int]) -> str:\n    return ''\n",
            "scalar key type",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(p: bytes | None) -> str:\n    return ''\n",
            "scalar key type",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> dict[str, str]:\n    return {}\n",
            "return",
        ),
        ("@lru_cache(maxsize=8)\ndef f(s: str):\n    return s\n", "return"),
        (
            "class C:\n    @lru_cache(maxsize=8)\n    def f(self, s: str) -> str:\n"
            "        return s\n",
            "module-level",
        ),
        (
            "def outer():\n    @lru_cache(maxsize=8)\n    def f(s: str) -> str:\n"
            "        return s\n    return f\n",
            "module-level",
        ),
        (
            "_TABLE = {'a': 'b'}\n@lru_cache(maxsize=8)\n"
            "def f(s: str) -> str:\n    return _TABLE.get(s, s)\n",
            "reads '_TABLE'",
        ),
        (
            "_P = 'a'\n_P = 'b'\n@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n"
            "    return _P + s\n",
            "reads '_P'",
        ),
        (
            "from os.path import basename\n@lru_cache(maxsize=8)\n"
            "def f(s: str) -> str:\n    return basename(s)\n",
            "reads 'basename'",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    print(s)\n    return s\n",
            "reads 'print'",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    out = {}\n"
            "    out[s] = s\n    return s\n",
            "subscript store",
        ),
        (
            "_N = 0\n@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    global _N\n"
            "    return s\n",
            "global",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    parts = []\n"
            "    parts.append(s)\n    return s\n",
            "non-scalar method .append",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return re.sub('a', 'b', s)\n",
            "calls re.sub",
        ),
        ("@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    yield s\n", "yield"),
        (
            "def _h(s: str) -> str:\n    print(s)\n    return s\n"
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return _h(s)\n",
            "non-conforming same-module function '_h'",
        ),
        (
            "def deco(fn):\n    return fn\n@lru_cache(maxsize=8)\n@deco\n"
            "def f(s: str) -> str:\n    return s\n",
            "stacked decorators",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return s\n"
            "def reset() -> None:\n    f.cache_clear()\n",
            "cache_clear",
        ),
        (
            "_TABLE = {'a': 'b'}\n@lru_cache(maxsize=8)\n"
            "def f(s: str, table: str = _TABLE['a']) -> str:\n    return s + table\n",
            "parameter default _TABLE['a'] is not a literal or module constant",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str, *, suffix: str = load()) -> str:\n"
            "    return s + suffix\n",
            "parameter default load() is not a literal or module constant",
        ),
        (
            "from functools import lru_cache as lc\n@lc\ndef f(s: str) -> str:\n    return s\n",
            "bare lru_cache",
        ),
        (
            "from functools import cache as memoize\n@memoize\ndef f(s: str) -> str:\n    return s\n",
            "functools.cache",
        ),
        (
            "import functools as ft\n@ft.cache\ndef f(s: str) -> str:\n    return s\n",
            "functools.cache",
        ),
        (
            "def f(s: str) -> str:\n    return s\ng = lru_cache(maxsize=8)(f)\n",
            "call-form cache wrapper",
        ),
        (
            "import functools\ndef f(s: str) -> str:\n    return s\ng = functools.cache(f)\n",
            "call-form cache wrapper",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str, **options: str) -> str:\n    return s\n",
            "*args/**kwargs",
        ),
        ("@lru_cache(maxsize=8)\nasync def f(s: str) -> str:\n    return s\n", "async function"),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    s.seen = True\n    return s\n",
            "attribute/subscript store",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return s\n"
            "def stats() -> object:\n    return f.cache_info()\n",
            "cache_clear/cache_info",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return s\nreset = f.cache_clear\n",
            "cache_clear/cache_info",
        ),
        (
            "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return s\n"
            "reset = getattr(f, 'cache_clear')\n",
            "cache_clear/cache_info",
        ),
        ("memo = lru_cache\n@memo\ndef f(s: str) -> str:\n    return s\n", "bare lru_cache"),
        (
            "import functools\nmemo = functools.cache\n@memo\ndef f(s: str) -> str:\n    return s\n",
            "functools.cache",
        ),
        (
            "import functools\na = functools.lru_cache\nb = a\n@b(maxsize=8)\n"
            "def f(s: str) -> str:\n    print(s)\n    return s\n",
            "reads 'print'",
        ),
        (
            "memo = lru_cache\ndef f(s: str) -> str:\n    return s\ng = memo(maxsize=8)(f)\n",
            "call-form cache wrapper",
        ),
    ],
)
def test_near_miss_memos_fail_the_predicate(source: str, expected: str) -> None:
    hits = [h for h in _scan(_HEADER + source) if h.label == "f"]
    assert hits, source
    violations = hits[0].violations
    assert any(expected in violation for violation in violations), violations
    (failure,) = gate_failures(hits, [])
    assert ":f @" in failure and expected in failure, failure


def test_call_form_wrapper_is_one_site_named_by_the_wrapped_function() -> None:
    hits = _scan(
        _HEADER + "def _f(s: str) -> str:\n    return s\nf = lru_cache(maxsize=8)(_f)\n"
    )
    assert [(h.label, h.kind, h.owner) for h in hits] == [("_f", "lru_cache", "<module>")]
    (failure,) = gate_failures(hits, [])
    assert ":_f @lru_cache" in failure and "call-form" in failure


def test_aliased_conforming_memo_is_a_counted_site() -> None:
    hits = _scan(_HEADER + "memo = lru_cache\n@memo(maxsize=8)\ndef f(s: str) -> str:\n    return s\n")
    assert [(h.label, h.kind, h.violations) for h in hits] == [("f", "lru_cache", ())]
    assert memo_hits(hits) == hits


def test_literal_and_module_constant_defaults_are_admitted() -> None:
    hits = _scan(
        _HEADER
        + "_SEP = '-'\n@lru_cache(maxsize=8)\n"
        "def f(s: str, sep: str = _SEP, tail: str | None = None) -> str:\n"
        "    return s + sep + (tail or '')\n"
    )
    assert [(h.label, h.violations) for h in hits] == [("f", ())]


def test_non_functools_cache_call_is_not_a_site() -> None:
    hits = _scan("def run(cache, f):\n    return cache(f)\n")
    assert hits == []


def test_cache_control_elsewhere_in_production_disqualifies_the_memo() -> None:
    hits, _residual = scan_source(
        rel_path="synthetic.py",
        module="synthetic",
        text=_HEADER + "@lru_cache(maxsize=8)\ndef f(s: str) -> str:\n    return s\n",
        cache_controlled=frozenset({"f"}),
    )
    assert "production code calls its cache_clear/cache_info" in hits[0].violations


# ---------------------------------------------------------------------------
# Language counterexamples: typed=True discriminates immediate arguments only
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("shape", ["tuple", "record"])
def test_typed_cache_only_discriminates_immediate_arguments(shape: str) -> None:
    """Language counterexample and fixed-domain key; not a production cache finding."""
    from dataclasses import dataclass
    from functools import lru_cache

    @dataclass(frozen=True)
    class Row:
        value: bool | int | float

    @lru_cache(maxsize=8, typed=True)
    def species(value):
        return type(value[0] if shape == "tuple" else value.value)

    values = [(v,) if shape == "tuple" else Row(v) for v in (True, 1, 1.0)]
    assert [species(v) for v in values] == [bool, bool, bool]
    assert species.cache_info().misses == 1

    @lru_cache(maxsize=8)
    def owned_key_species(key):
        return key[0]

    # The owned key's exact finite species field distinguishes the accepted
    # scalar alternatives; this is not a generic recursive key framework.
    assert [owned_key_species((type(v), v)) for v in (True, 1, 1.0)] == [bool, int, float]
    assert owned_key_species.cache_info().misses == 3


def test_nominal_key_domains_remain_distinct_where_required() -> None:
    from dataclasses import dataclass
    from enum import IntEnum
    from functools import lru_cache

    class First(IntEnum):
        ITEM = 1

    class Second(IntEnum):
        ITEM = 1

    @dataclass(frozen=True)
    class FirstId:
        value: int

    @dataclass(frozen=True)
    class SecondId:
        value: int

    @lru_cache(maxsize=8)
    def species(key):
        return key[0]

    assert First.ITEM == Second.ITEM
    assert species((type(First.ITEM), First.ITEM)) is First
    assert species((type(Second.ITEM), Second.ITEM)) is Second
    assert FirstId(1) != SecondId(1)
    # Already admitted homogeneous fields need no recursive type tags.
    assert FirstId(1) == FirstId(1)
