"""Manual semantic-cache curtain (PY-320).

Scanner: ``scripts/inventory_manual_semantic_caches.py``.

A manual cache in core+substrate is either a ``LOCAL_MEMO`` or a
``PY320_SERVICE`` owner class; every other hit (module globals, cache fields on
frozen carriers, escaping locals, non-conforming owners) fails the gate. Each
PY320_SERVICE names a cold/warm parity test and a changed-premise falsifier in
``_SERVICE_PROOF_TESTS``. Hard-zero: parse failures.
"""

import ast
from functools import cache
from pathlib import Path

import pytest

from scripts.inventory_manual_semantic_caches import (
    ManualCacheHit,
    ManualCacheResidual,
    gate_failures,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_manual_semantic_caches_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]

# PY320_SERVICE owner -> (cold/warm parity test, changed-premise falsifier).
_SERVICE_PROOF_TESTS: dict[str, tuple[str, str]] = {
    "lawvm.core.ctsf_corpus_cache:_DefaultCorpusCache": (
        "tests/test_ctsf_gate_se.py::test_se_real_corpus_scores_deterministically",
        "tests/test_ctsf_gate.py::test_default_corpus_cache_contract_is_hermetic",
    ),
    "lawvm.core.state_head:StateHeadCache": (
        "tests/test_state_head.py::test_state_head_cache_matches_canonical_hash_and_reuses_identity",
        "tests/test_state_head.py::test_state_head_cache_recomputes_for_changed_state",
    ),
    "lawvm.core.operation_calculus:StateHeadMemo": (
        "tests/test_state_head.py::test_state_head_memo_cold_warm_parity",
        "tests/test_state_head.py::test_state_head_memo_recomputes_for_changed_state",
    ),
    "lawvm.core.operation_calculus:_CanonicalNodeBytesCache": (
        "tests/test_state_head.py::test_canonical_node_bytes_cache_cold_warm_parity",
        "tests/test_state_head.py::test_canonical_node_bytes_cache_recomputes_changed_subtree",
    ),
    "lawvm.substrate.transition_graph_interlinks:SurfaceTextSpanPlacer": (
        "tests/test_fi_export_transition_graph.py::test_surface_text_placer_cold_warm_parity",
        "tests/test_fi_export_transition_graph.py::test_surface_text_placer_changed_key_recomputes",
    ),
    "lawvm.substrate.transition_graph_interlinks:InterlinkTargetPreviewCache": (
        "tests/test_fi_interlink_targets.py::test_interlink_target_preview_cache_cold_warm_parity",
        "tests/test_fi_interlink_targets.py::test_interlink_target_preview_cache_changed_locator_recomputes",
    ),
    "lawvm.substrate.transition_graph_replay:ReplayMaterializationCache": (
        "tests/test_fi_rematerialization_retains_subject.py::test_replay_materialization_cache_cold_warm_parity",
        "tests/test_fi_rematerialization_retains_subject.py::test_replay_materialization_cache_changed_instant_recomputes",
    ),
}


@cache
def _scan_repo():
    """Scan the tree once per test module."""
    return scan_tree(_REPO_ROOT)


def _scan(text: str) -> list[ManualCacheHit]:
    hits, residual = scan_source(rel_path="synthetic.py", module="synthetic", text=text)
    assert residual is None
    return hits


def _test_function_exists(node_id: str) -> bool:
    path, *qualname = node_id.split("::")
    file = _REPO_ROOT / path
    if not file.is_file() or not qualname or not qualname[-1].startswith("test_"):
        return False
    body: list[ast.stmt] = ast.parse(file.read_text(encoding="utf-8")).body
    for part in qualname[:-1]:
        owner = next(
            (s for s in body if isinstance(s, ast.ClassDef) and s.name == part), None
        )
        if owner is None:
            return False
        body = owner.body
    return any(
        isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == qualname[-1]
        for s in body
    )


class TestManualSemanticCacheCurtain:
    def test_live_tree_passes_the_gate(self) -> None:
        hits, residuals = _scan_repo()
        failures = gate_failures(hits, residuals)
        assert failures == [], "\n".join(failures)
        assert any(h.scope == "service" for h in hits), "scanner found no services"

    def test_service_proof_list_matches_conforming_services(self) -> None:
        hits, _residuals = _scan_repo()
        services = {
            f"{h.module}:{h.symbol}"
            for h in hits
            if h.scope == "service" and h.is_categorical
        }
        assert services == set(_SERVICE_PROOF_TESTS), (
            "Every PY320_SERVICE needs a parity and a changed-premise test in "
            "_SERVICE_PROOF_TESTS (and only those): "
            f"missing={sorted(services - set(_SERVICE_PROOF_TESTS))} "
            f"extra={sorted(set(_SERVICE_PROOF_TESTS) - services)}"
        )

    @pytest.mark.parametrize("service", sorted(_SERVICE_PROOF_TESTS))
    def test_service_proof_tests_exist(self, service: str) -> None:
        parity, falsifier = _SERVICE_PROOF_TESTS[service]
        assert parity != falsifier
        missing = [node for node in (parity, falsifier) if not _test_function_exists(node)]
        assert missing == [], f"{service}: missing proof tests {missing}"

    def test_module_global_cache_fails_naming_site_and_clause(self) -> None:
        hits = _scan("_AMBIENT_CACHE: dict[str, int] = {}\n")
        assert [(h.scope, h.symbol) for h in hits] == [("module", "_AMBIENT_CACHE")]
        assert gate_failures(hits, []) == [
            "synthetic.py:1 <module>:_AMBIENT_CACHE (module) is neither a "
            "LOCAL_MEMO nor a PY320_SERVICE (PY-320): module-global cache; no "
            "categorical allowance"
        ]

    def test_parse_failure_fails(self) -> None:
        residual = ManualCacheResidual(
            kind="parse_failure", module="m", detail="bad", path="src/m.py"
        )
        assert gate_failures([], [residual]) == ["parse_failure src/m.py: bad"]

    def test_categorical_hits_pass(self) -> None:
        hits = _scan(_CLEAN_LOCAL_MEMO + _CLEAN_SERVICE)
        assert hits and all(h.is_categorical for h in hits)
        assert gate_failures(hits, []) == []

    def test_surface_placer_clear_empties_memos(self) -> None:
        from lawvm.substrate.transition_graph_interlinks import (
            RenderedTextSegment,
            SurfaceTextSpanPlacer,
        )

        placer = SurfaceTextSpanPlacer(
            segments_by_date={
                "2024-01-01": [
                    RenderedTextSegment(
                        date="2024-01-01",
                        address="section:1",
                        segment_index=0,
                        text="Alpha",
                    )
                ]
            }
        )
        placer._cache[("Alpha", "")] = []
        placer._segment_groups_cache["x"] = []
        placer.clear()
        assert placer._cache == {}
        assert placer._segment_groups_cache == {}
        assert placer._occurrence_cache == {}

    def test_same_named_caches_in_distinct_lexical_owners_remain_distinct(self) -> None:
        hits = _scan(
            "class First:\n"
            "    def build(self):\n"
            "        value_cache: dict[str, int] = {}\n"
            "        return value_cache\n"
            "\n"
            "class Second:\n"
            "    def build(self):\n"
            "        value_cache: dict[str, int] = {}\n"
            "        return value_cache\n"
        )
        caches = [hit for hit in hits if hit.symbol == "value_cache"]
        assert len(caches) == 2
        assert {hit.owner for hit in caches} == {"First.build", "Second.build"}
        failures = gate_failures(caches, [])
        assert len(failures) == 2
        assert "First.build:value_cache" in failures[0]
        assert "Second.build:value_cache" in failures[1]


# ---------------------------------------------------------------------------
# LOCAL_MEMO: clean fixture and near misses
# ---------------------------------------------------------------------------

_CLEAN_LOCAL_MEMO = """\
def _helper(memo: dict[str, int], key: str) -> int:
    return memo.get(key, 0)


def compute(keys: list[str]) -> int:
    value_cache: dict[str, int] = {}
    other_cache = dict()

    def lookup(key: str) -> int:
        if key in value_cache:
            return value_cache[key]
        value_cache[key] = len(key)
        return value_cache[key]

    total = sum(lookup(key) for key in keys)
    for key in value_cache:
        total += _helper(value_cache, key=key)
        other_cache[key] = 1
    if not other_cache:
        return 0
    return total + _helper(other_cache, "k")
"""


def test_clean_local_memo_is_categorical() -> None:
    hits = _scan(_CLEAN_LOCAL_MEMO)
    assert {h.symbol: h.violations for h in hits} == {
        "value_cache": (),
        "other_cache": (),
    }
    assert {h.scope for h in hits} == {"local"}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("    memo_cache = {}\n    return memo_cache\n", "returned"),
        ("    memo_cache = {}\n    return (memo_cache, 1)\n", "escapes as Tuple"),
        ("    memo_cache = {}\n    alias = memo_cache\n    return alias\n", "aliased"),
        ("    memo_cache = {}\n    self.memo = memo_cache\n", "stored to an attribute"),
        ("    global memo_cache\n    memo_cache = {}\n", "global/nonlocal"),
        ("    memo_cache = {'seed': 1}\n    return 0\n", "not an empty"),
        ("    memo_cache = dict(seed=1)\n    return 0\n", "not an empty"),
        (
            "    memo_cache = {}\n"
            "    def key(x):\n"
            "        return memo_cache.setdefault(x, x)\n"
            "    return sorted(self, key=key)\n",
            "captured by closure 'key' that escapes",
        ),
        (
            "    memo_cache = {}\n"
            "    def lookup(x):\n"
            "        return memo_cache.get(x)\n"
            "    return lookup\n",
            "captured by closure 'lookup' that escapes",
        ),
        (
            "    memo_cache = {}\n    return sorted(self, key=lambda x: memo_cache.get(x))\n",
            "captured by a lambda",
        ),
        ("    memo_cache = {}\n    self.holder = Holder(memo_cache)\n", "passed to constructor Holder()"),
        ("    memo_cache = {}\n    return Holder(cache=memo_cache)\n", "passed to constructor Holder()"),
        ("    memo_cache = {}\n    _ALL.append(memo_cache)\n", "passed to method append()"),
        ("    memo_cache = {}\n    _ALL.append(wrap(memo_cache))\n", "passed to method append()"),
        ("    memo_cache = {}\n    return Holder(wrap(memo_cache))\n", "passed to constructor Holder()"),
        ("    memo_cache = {}\n    return factories[0](memo_cache)\n", "passed to a computed callee"),
        (
            "    memo_cache = {}\n    self.holder = make_holder(memo_cache)\n",
            "passed to a helper whose result is stored to an attribute or container",
        ),
        (
            "    memo_cache = {}\n    rows[0] = make_holder(memo_cache)\n",
            "passed to a helper whose result is stored to an attribute or container",
        ),
        (
            "    global _HOLDER\n    memo_cache = {}\n    _HOLDER = make_holder(memo_cache)\n",
            "passed to a helper whose result is stored to a global",
        ),
        ("    memo_cache = {}\n    return memo_cache.get\n", "bound method .get escapes"),
        (
            "    memo_cache = {}\n    self.lookup = memo_cache.__getitem__\n",
            "bound method .__getitem__ escapes",
        ),
        ("    memo_cache = {}\n    yield memo_cache.setdefault\n", "bound method .setdefault escapes"),
        ("    memo_cache = {}\n    memo_cache = build()\n    return 0\n", "rebound"),
        ("    memo_cache = {}\n    memo_cache = shared\n    return 0\n", "rebound"),
        ("    memo_cache = {}\n    rows[key] = memo_cache\n", "stored to an attribute or container"),
    ],
)
def test_near_miss_local_memo_fails(body: str, expected: str) -> None:
    hits = [h for h in _scan("def f(self):\n" + body) if h.symbol == "memo_cache"]
    assert hits, body
    assert any(expected in violation for violation in hits[0].violations), hits[0].violations
    (failure,) = gate_failures(hits, [])
    assert "neither a LOCAL_MEMO" in failure and expected in failure, failure


def test_memo_rebound_through_nonlocal_fails_at_both_bindings() -> None:
    source = (
        "def f():\n"
        "    memo_cache = {}\n"
        "    def g():\n"
        "        nonlocal memo_cache\n"
        "        memo_cache = shared\n"
        "    g()\n"
        "    return 0\n"
    )
    hits = _scan(source)
    assert [(h.owner, h.line) for h in hits] == [("f", 2), ("f.g", 5)]
    assert all("declared global/nonlocal at line 4" in h.violations for h in hits)
    assert len(gate_failures(hits, [])) == 2


def test_memo_reset_to_an_empty_memo_stays_categorical() -> None:
    source = "def f(keys):\n    memo_cache = {}\n    memo_cache = {}\n    return len(keys)\n"
    assert [h.violations for h in _scan(source)] == [(), ()]


@pytest.mark.parametrize(
    "source",
    [
        "def f(x, _cache={}):\n    return _cache.get(x)\n",
        "def f(x, *, seen=set()):\n    return x in seen\n",
        "def f(x, rows=[]):\n    return rows\n",
        "key = lambda x, _memo=dict(): _memo.setdefault(x, x)\n",
    ],
)
def test_mutable_parameter_default_fails(source: str) -> None:
    hits = [h for h in _scan(source) if h.scope == "default"]
    assert len(hits) == 1, _scan(source)
    (failure,) = gate_failures(hits, [])
    assert "mutable parameter default persists across calls" in failure, failure


def test_immutable_parameter_defaults_are_not_hits() -> None:
    assert _scan("def f(x, sep='-', parts=(), limit=None):\n    return x\n") == []


def test_cache_named_global_rebound_in_a_function_fails() -> None:
    source = "def f():\n    global _LABEL_CACHE\n    _LABEL_CACHE = build_labels()\n"
    (hit,) = _scan(source)
    assert hit.scope == "local" and "declared global/nonlocal at line 2" in hit.violations


def test_memo_passed_to_a_function_whose_result_is_returned_is_categorical() -> None:
    source = (
        "def f(keys):\n"
        "    memo_cache = {}\n"
        "    rows = [project(key, memo_cache) for key in keys]\n"
        "    return finish(rows, memo=memo_cache)\n"
    )
    assert [h.violations for h in _scan(source)] == [()]


def test_local_service_instance_is_a_use_not_a_site() -> None:
    hits = _scan(
        "def fold(memo: StateHeadMemo | None = None):\n"
        "    state_head_cache = StateHeadCache()\n"
        "    current: StateHeadMemo | None = memo\n"
        "    return 0\n"
    )
    assert hits == []


def test_local_memo_annotated_with_a_memo_alias_is_still_a_local_memo() -> None:
    source = "def f():\n    wave_plan_cache: WavePlanMemo = {}\n    return wave_plan_cache\n"
    (hit,) = _scan(source)
    assert hit.scope == "local" and any("returned" in v for v in hit.violations)


@pytest.mark.parametrize(
    "source",
    [
        "from collections import defaultdict\n_ROWS_MEMO = defaultdict(list)\n",
        "import weakref\n_target_memo = weakref.WeakValueDictionary()\n",
        "_SEEN_CACHE: set[str] = set()\n",
        "_PENDING_CACHE = []\n",
        "_LABEL_CACHE = build_labels()\n",
        "_LABEL_CACHE = None\n",
    ],
)
def test_module_global_mutable_cache_or_memo_fails(source: str) -> None:
    (hit,) = _scan(source)
    assert hit.scope == "module"
    assert hit.violations == ("module-global cache; no categorical allowance",)


# ---------------------------------------------------------------------------
# PY320_SERVICE: clean fixture and near misses
# ---------------------------------------------------------------------------

_CLEAN_SERVICE = """\
from dataclasses import dataclass, field


@dataclass(slots=True, eq=False)
class PlacementMemo:
    source: str
    _value_cache: dict[str, int] = field(default_factory=dict)
    _order_cache: dict[str, str] = field(default_factory=dict)
    _entries: list[str] = field(default_factory=list)

    def clear(self) -> None:
        self._value_cache.clear()
        self._order_cache = {}
        self._entries.clear()


class SlotsMemo:
    __slots__ = ("_lookup_cache",)

    def __init__(self) -> None:
        self._lookup_cache: dict[str, int] = {}

    def clear(self) -> None:
        self._lookup_cache.clear()
"""


def test_clean_service_collapses_fields_into_one_owner_site() -> None:
    hits = _scan(_CLEAN_SERVICE)
    services = [h for h in hits if h.scope == "service"]
    assert [(h.symbol, h.violations) for h in services] == [
        ("PlacementMemo", ()),
        ("SlotsMemo", ()),
    ]
    assert [h for h in hits if h.scope != "service"] == []


def test_service_owner_found_by_self_cache_attribute_in_any_class() -> None:
    source = _CLEAN_SERVICE.replace("class SlotsMemo", "class Resolver")
    services = {h.symbol: h.violations for h in _scan(source) if h.scope == "service"}
    assert services == {"PlacementMemo": (), "Resolver": ()}
    lazy = (
        "class Resolver:\n"
        "    def lookup(self, key):\n"
        "        self._target_cache = {}\n"
        "        return key\n"
    )
    (hit,) = _scan(lazy)
    assert (hit.scope, hit.symbol) == ("service", "Resolver")
    assert "neither a slots dataclass nor a __slots__ class" in hit.violations
    assert "defines no clear()" in hit.violations


def test_cache_named_protocol_is_not_a_service_owner() -> None:
    source = (
        "from typing import Protocol\n"
        "class ArtifactCache(Protocol):\n"
        "    def read(self, key: str) -> str: ...\n"
    )
    assert _scan(source) == []


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("@dataclass(slots=True, eq=False)", "@dataclass(frozen=True, slots=True)", "frozen carrier"),
        ("@dataclass(slots=True, eq=False)", "@dataclass(eq=False)", "without slots=True"),
        ("@dataclass(slots=True, eq=False)", "@dataclass(slots=True)", "without eq=False"),
        ("@dataclass(slots=True, eq=False)", "@dataclass(slots=True, eq=True)", "without eq=False"),
        (
            "@dataclass(slots=True, eq=False)",
            "@dataclass(slots=True, eq=False, unsafe_hash=True)",
            "unsafe_hash=True",
        ),
        (
            "    def clear(self) -> None:\n        self._value",
            "    __hash__ = object.__hash__\n\n    def clear(self) -> None:\n        self._value",
            "assigns __hash__",
        ),
        ("    def clear(self) -> None:\n        self._value", "    def reset(self) -> None:\n        self._value", "defines no clear()"),
        ("        self._order_cache = {}\n", "", "does not reset '_order_cache'"),
        ("        self._entries.clear()\n", "", "does not reset '_entries'"),
        (
            "    def clear(self) -> None:\n        self._value",
            "    def __eq__(self, other: object) -> bool:\n        return True\n\n"
            "    def clear(self) -> None:\n        self._value",
            "defines __eq__",
        ),
        (
            "    def clear(self) -> None:\n        self._value",
            "    def to_jsonable_dict(self) -> dict[str, int]:\n        return {}\n\n"
            "    def clear(self) -> None:\n        self._value",
            "defines to_jsonable_dict",
        ),
        (
            "    def clear(self) -> None:\n        self._value",
            "    @classmethod\n    def from_json(cls, raw: str) -> 'PlacementMemo':\n"
            "        return cls(raw)\n\n"
            "    def clear(self) -> None:\n        self._value",
            "defines from_json",
        ),
        (
            "    def clear(self) -> None:\n        self._value",
            "    def __hash__(self) -> int:\n        return 0\n\n"
            "    def clear(self) -> None:\n        self._value",
            "defines __hash__",
        ),
        (
            "    def clear(self) -> None:\n        self._value",
            "    __eq__ = object.__eq__\n\n    def clear(self) -> None:\n        self._value",
            "assigns __eq__",
        ),
        ("\n\nclass SlotsMemo", "\n\n_SHARED = PlacementMemo('x')\n\n\nclass SlotsMemo", "bound at module scope"),
        ("\n\nclass SlotsMemo", "\n\n_SHARED = {'x': PlacementMemo('x')}\n\n\nclass SlotsMemo", "bound at module scope"),
        ("\n\nclass SlotsMemo", "\n\nif FLAG:\n    _SHARED = PlacementMemo('x')\n\n\nclass SlotsMemo", "bound at module scope"),
        ("\n\nclass SlotsMemo", "\n\n_SHARED: PlacementMemo | None = None\n\n\nclass SlotsMemo", "bound at module scope"),
        (
            "\n\nclass SlotsMemo",
            "\n\n@dataclass(frozen=True, slots=True)\nclass Bundle:\n    memo: PlacementMemo\n"
            "\n\nclass SlotsMemo",
            "field of frozen dataclass Bundle",
        ),
        ("\n\nclass SlotsMemo", "\n\nregister_wire_codec(PlacementMemo)\n\n\nclass SlotsMemo", "registered by register_wire_codec"),
    ],
)
def test_near_miss_service_fails(old: str, new: str, expected: str) -> None:
    assert old in _CLEAN_SERVICE
    hits = [h for h in _scan(_CLEAN_SERVICE.replace(old, new, 1)) if h.symbol == "PlacementMemo"]
    assert len(hits) == 1
    assert any(expected in violation for violation in hits[0].violations), hits[0].violations
    (failure,) = gate_failures(hits, [])
    assert "neither a LOCAL_MEMO" in failure and expected in failure, failure


def test_plain_class_without_slots_or_with_class_level_cache_fails() -> None:
    source = (
        "class Memo:\n"
        "    _shared_cache = {}\n"
        "    def clear(self) -> None:\n"
        "        self._shared_cache.clear()\n"
    )
    (hit,) = _scan(source)
    assert hit.scope == "service"
    assert "neither a slots dataclass nor a __slots__ class" in hit.violations
    assert "class-level cache attribute '_shared_cache'" in hit.violations


def test_class_level_cache_named_enum_value_is_not_an_owner() -> None:
    assert _scan("class Mode(StrEnum):\n    CORRUPT_CACHE = 'corrupt_cache'\n") == []
    (hit,) = _scan("class Mode:\n    _shared_cache = build()\n")
    assert hit.scope == "service"
    assert "class-level cache attribute '_shared_cache'" in hit.violations


def test_setattr_cache_attribute_is_found_and_must_be_reset() -> None:
    source = (
        "class Resolver:\n"
        "    __slots__ = ('_label_cache',)\n"
        "    def __init__(self) -> None:\n"
        "        object.__setattr__(self, '_label_cache', {})\n"
        "    def clear(self) -> None:\n"
        "        setattr(self, '_label_cache', {})\n"
    )
    (hit,) = _scan(source)
    assert (hit.scope, hit.symbol, hit.violations) == ("service", "Resolver", ())
    (missed,) = _scan(source.replace("        setattr(self, '_label_cache', {})\n", "        pass\n"))
    assert missed.violations == ("clear() does not reset '_label_cache'",)
    frozen = (
        "@dataclass(frozen=True, slots=True)\n"
        "class Carrier:\n"
        "    label: str\n"
        "    def __post_init__(self) -> None:\n"
        "        object.__setattr__(self, '_label_cache', {})\n"
    )
    (carrier,) = _scan(frozen)
    assert carrier.violations == ("frozen carrier holds a cache field",)


def test_frozen_carrier_cache_field_fails_never_a_service() -> None:
    source = (
        "import dataclasses\n"
        "@dataclasses.dataclass(frozen=True, slots=True)\n"
        "class ReplayBundle:\n"
        "    statute_id: str\n"
        "    materialization_cache: dict[object, object] = "
        "dataclasses.field(default_factory=dict)\n"
        "    def clear(self) -> None:\n"
        "        self.materialization_cache.clear()\n"
    )
    (hit,) = _scan(source)
    assert (hit.scope, hit.symbol) == ("service", "ReplayBundle")
    assert hit.violations == ("frozen carrier holds a cache field",)


def test_service_binding_in_another_production_module_fails(tmp_path: Path) -> None:
    core = tmp_path / "src/lawvm/core"
    other = tmp_path / "src/lawvm/finland"
    core.mkdir(parents=True)
    other.mkdir(parents=True)
    (core / "memo.py").write_text(_CLEAN_SERVICE, encoding="utf-8")
    (other / "carrier.py").write_text(
        "from dataclasses import dataclass\n"
        "from lawvm.core.memo import PlacementMemo\n"
        "@dataclass(frozen=True, slots=True)\n"
        "class Holder:\n"
        "    memo: 'PlacementMemo | None' = None\n",
        encoding="utf-8",
    )
    hits, residuals = scan_tree(tmp_path)
    assert residuals == []
    (service,) = [h for h in hits if h.symbol == "PlacementMemo"]
    assert service.violations == (
        "instance is a field of frozen dataclass Holder (src/lawvm/finland/carrier.py)",
    )


def test_service_bound_at_module_scope_in_another_production_module_fails(tmp_path: Path) -> None:
    core = tmp_path / "src/lawvm/core"
    other = tmp_path / "src/lawvm/finland"
    core.mkdir(parents=True)
    other.mkdir(parents=True)
    (core / "memo.py").write_text(_CLEAN_SERVICE, encoding="utf-8")
    (other / "shared.py").write_text(
        "from lawvm.core.memo import PlacementMemo\n_SHARED = PlacementMemo('x')\n",
        encoding="utf-8",
    )
    hits, residuals = scan_tree(tmp_path)
    assert residuals == []
    (service,) = [h for h in hits if h.symbol == "PlacementMemo"]
    assert service.violations == (
        "instance bound at module scope (src/lawvm/finland/shared.py:2)",
    )
