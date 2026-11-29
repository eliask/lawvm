"""Carrier pickle/copy lifecycle-hook curtain (carrier-lifecycle hard-zero detector).

Scanner: ``scripts/inventory_carrier_lifecycle_hooks.py``.
Baseline: ``tests/data/carrier_lifecycle_hooks_baseline.json``.

Hard-zero unauthorized ``__copy__`` / ``__deepcopy__`` / ``__getstate__`` /
``__setstate__`` / ``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__*`` /
``copyreg`` hooks on the semantic cone (core+substrate), except the categorical
denial-only and constructor-replay shapes (standard section 8.2). There is no
per-site allowlist. Does not authorize pickle as a LawVM codec (PY-002).
"""

import json
from functools import cache
from pathlib import Path

import pytest

from scripts.inventory_carrier_lifecycle_hooks import (
    CarrierLifecycleHookCurtainError,
    LifecycleHookHit,
    main as inventory_main,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    unauthorized_hits,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_carrier_lifecycle_hooks_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@cache
def _scan_repo():
    """Scan the tree once per test module."""
    return scan_tree(repo_root=_REPO_ROOT)
_BASELINE: dict[str, object] = {"scan_roots": ["src/lawvm/core", "src/lawvm/substrate"]}
_BASELINE_PATH = _REPO_ROOT / "tests/data/carrier_lifecycle_hooks_baseline.json"


class TestCarrierLifecycleHookCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = _scan_repo()
        hard = hard_zero_residuals(residuals)
        assert hard == [], (
            "Hard-zero residuals must be empty. Found:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard)
        )

    def test_gate_clear_against_baseline(self) -> None:
        assert _BASELINE_PATH.exists(), (
            f"Missing {_BASELINE_PATH}; generate with "
            "`uv run python scripts/inventory_carrier_lifecycle_hooks.py "
            "--update-baseline`."
        )
        hits, residuals = _scan_repo()
        evaluate_against_baseline(hits, residuals, load_baseline(_BASELINE_PATH))
        assert unauthorized_hits(hits) == []

    def test_hook_identity_ignores_inserted_blank_lines(self) -> None:
        source = (
            "class FrozenDict:\n"
            "    def __deepcopy__(self, memo):\n"
            "        return self\n"
        )
        shifted = "\n\n\n" + source
        original, original_residual = scan_source(
            rel_path="synthetic.py", text=source
        )
        shifted_hits, shifted_residual = scan_source(
            rel_path="synthetic.py", text=shifted
        )
        assert original_residual is None
        assert shifted_residual is None
        assert original[0].line != shifted_hits[0].line
        assert original[0].site_key == shifted_hits[0].site_key
        assert original[0].site_key.startswith("synthetic.py:FrozenDict:__deepcopy__:ast=")

    def test_nested_hook_owner_is_qualified(self) -> None:
        hits, residual = scan_source(
            rel_path="synthetic.py",
            text=(
                "class Outer:\n"
                "    class Inner:\n"
                "        def __deepcopy__(self, memo):\n"
                "            return self\n"
            ),
        )
        assert residual is None
        assert hits[0].class_name == "Outer.Inner"
        assert hits[0].site_key.startswith("synthetic.py:Outer.Inner:__deepcopy__:ast=")

    def test_class_nested_in_function_is_discovered_and_qualified(self) -> None:
        hits, residual = scan_source(
            rel_path="synthetic.py",
            text=(
                "def factory():\n"
                "    class Local:\n"
                "        def __deepcopy__(self, memo):\n"
                "            return self\n"
            ),
        )
        assert residual is None
        assert len(hits) == 1
        assert hits[0].class_name == "factory.Local"
        assert ":factory.Local:__deepcopy__:ast=" in hits[0].site_key

    def test_unauthorized_reduce_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Carrier:\n"
                "    def __reduce__(self):\n"
                "        return (Carrier, ())\n"
            ),
        )
        assert residual is None
        assert unauthorized_hits(hits)
        with pytest.raises(CarrierLifecycleHookCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], _BASELINE)

    def test_unauthorized_getstate_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "class Carrier:\n"
                "    def __getstate__(self):\n"
                "        return {}\n"
            ),
        )
        assert residual is None
        assert [h.kind for h in hits] == ["__getstate__"]

    def test_copyreg_pickle_is_hard_zero(self) -> None:
        hits, residual = scan_source(
            rel_path="src/lawvm/core/synthetic.py",
            text=(
                "import copyreg\n"
                "class Carrier:\n"
                "    pass\n"
                "copyreg.pickle(Carrier, lambda c: (Carrier, ()))\n"
            ),
        )
        assert residual is None
        assert any(h.kind == "copyreg_pickle" for h in hits)
        with pytest.raises(CarrierLifecycleHookCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], _BASELINE)

    def test_new_unallowlisted_site_fails(self) -> None:
        hits = [
            LifecycleHookHit(
                path="src/lawvm/core/example.py",
                line=1,
                kind="__deepcopy__",
                class_name="FreshCarrier",
                label="FreshCarrier.__deepcopy__",
            )
        ]
        with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
            evaluate_against_baseline(hits, [], _BASELINE)

    def test_frozen_dict_reduce_is_not_admitted_codec_path(self) -> None:
        """Negative doc: ``__reduce_ex__`` ≠ pickle integrity/codec admission."""
        from lawvm.core.frozen_values import FrozenDict

        reduced = FrozenDict({"k": 1}).__reduce_ex__(4)
        assert reduced[0] is FrozenDict
        assert reduced[1] == ({"k": 1},)
        # Reconstruction is constructor-shaped; PY-002 still forbids retained
        # pickle artifacts and core pickle imports (see eval/pickle ratchet).


def test_baseline_updater_writes_scan_roots_only(tmp_path: Path) -> None:
    output = tmp_path / "carrier_lifecycle_hooks.json"
    assert inventory_main(["--update-baseline", "--baseline", str(output)]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["scan_roots"] == _BASELINE["scan_roots"]
    assert "allowlisted_sites" not in payload


@pytest.mark.parametrize("hook,args", [
    ("__copy__", "self"), ("__deepcopy__", "self, memo"),
    ("__reduce__", "self"), ("__reduce_ex__", "self, protocol"),
])
def test_literal_denial_is_not_reconstruction(tmp_path: Path, hook: str, args: str) -> None:
    # Full inventory -> baseline consumer, with a real file under a declared root.
    root = tmp_path / "src/lawvm/core"
    root.mkdir(parents=True)
    (root / "bound.py").write_text(
        f'class BoundEvidence:\n    def {hook}({args}):\n        raise TypeError("process-bound evidence")\n',
        encoding="utf-8",
    )
    hits, residuals = scan_tree((root,), repo_root=tmp_path)
    assert len(hits) == 1 and hits[0].denial_only
    evaluate_against_baseline(hits, residuals, _BASELINE)


@pytest.mark.parametrize("body", [
    'return (Carrier, ())', 'return self',
    'log(); raise TypeError("no")', 'raise TypeError(message())',
    'raise OtherError("no")', 'raise TypeError("no") from cause()',
])
def test_non_literal_or_reconstructing_hooks_stay_forbidden(body: str) -> None:
    hits, residual = scan_source(rel_path="x.py", text=f'class Carrier:\n    def __reduce__(self):\n        {body}\n')
    assert residual is None
    assert not hits[0].denial_only
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        evaluate_against_baseline(hits, [], _BASELINE)


@pytest.mark.parametrize("prefix", [
    'TypeError = factory\n', 'from custom import TypeError\n',
    'from custom import *\n', 'def TypeError(message): pass\n',
])
def test_shadowed_exception_does_not_prove_denial(prefix: str) -> None:
    hits, _ = scan_source(rel_path="x.py", text=prefix + 'class C:\n    def __copy__(self):\n        raise TypeError("no")\n')
    assert not hits[0].denial_only


@pytest.mark.parametrize("signature", [
    '@decorator\n    def __copy__(self)', 'async def __copy__(self)',
    'def __copy__(self, TypeError)', 'def __getstate__(self)',
])
def test_denial_allowance_does_not_widen_hook_protocol(signature: str) -> None:
    hits, _ = scan_source(rel_path="x.py", text=f'class C:\n    {signature}:\n        raise TypeError("no")\n')
    assert not hits[0].denial_only


def test_cli_update_and_check_share_denial_classification(tmp_path: Path, monkeypatch, capsys) -> None:
    from scripts import inventory_carrier_lifecycle_hooks as inventory

    root = tmp_path / "src/lawvm/core"
    root.mkdir(parents=True)
    source = root / "bound.py"
    source.write_text('class BoundEvidence:\n    def __copy__(self):\n        raise TypeError("process-bound")\n', encoding="utf-8")
    scan = inventory.scan_tree
    monkeypatch.setattr(inventory, "scan_tree", lambda **_: scan((root,), repo_root=tmp_path))
    baseline = tmp_path / "baseline.json"
    assert inventory.main(["--update-baseline", "--baseline", str(baseline)]) == 0
    owned = baseline.read_bytes()
    assert "allowlisted_sites" not in json.loads(owned)
    assert inventory.main(["--check", "--baseline", str(baseline)]) == 0
    assert "denial_only=1, constructor_replay=0, unauthorized=0" in capsys.readouterr().out

    source.write_text('class BoundEvidence:\n    def __copy__(self):\n        return self\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="unexpected lifecycle hooks"):
        inventory.main(["--update-baseline", "--baseline", str(baseline)])
    assert baseline.read_bytes() == owned
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        inventory.main(["--check", "--baseline", str(baseline)])


def _hook(src: str, *, prefix: str = "from copy import deepcopy\n", fields: str = "    items: tuple\n"):
    hits, residual = scan_source(rel_path="x.py", text=prefix + "class Carrier:\n" + fields + src)
    assert residual is None and len(hits) == 1
    return hits[0]


_TWO_FIELDS = "    items: tuple\n    rows: tuple\n"


@pytest.mark.parametrize("src,fields", [
    ("    def __reduce_ex__(self, protocol):\n        return (Carrier, (dict(self),))\n", None),
    ("    def __reduce_ex__(self, protocol):\n        \"doc\"\n        return (Carrier, (tuple(self.items),))\n", None),
    ("    def __reduce__(self):\n        return (Carrier, (self.items,))\n", None),
    ("    @override\n    def __reduce_ex__(self, protocol: int) -> tuple:\n        return (Carrier, (dict(self),))\n", None),
    ("    def __deepcopy__(self, memo):\n        frozen = Carrier(deepcopy(dict(self), memo))\n"
     "        memo[id(self)] = frozen\n        return frozen\n", None),
    ("    def __deepcopy__(self, memo):\n        frozen = Carrier(self.items, deepcopy(self.rows, memo))\n"
     "        memo[id(self)] = frozen\n        return frozen\n", _TWO_FIELDS),
    ("    def __deepcopy__(self, memo):\n        frozen = Carrier({k: deepcopy(v, memo) for k, v in self.items()})\n"
     "        memo[id(self)] = frozen\n        return frozen\n", None),
    # ClassVar / InitVar members are not instance fields
    ("    def __reduce__(self):\n        return (Carrier, (self.items,))\n",
     "    items: tuple\n    KIND: ClassVar[str] = 'k'\n    seed: InitVar[int] = 0\n"),
    # literal __slots__ declares the fields when nothing is annotated
    ("    def __reduce__(self):\n        return (Carrier, (self.items,))\n", "    __slots__ = ('items',)\n"),
    ("    def __reduce__(self):\n        return (Carrier, (self.items,))\n", "    __slots__ = 'items'\n    items: tuple\n"),
])
def test_constructor_replay_hooks_do_not_count(src: str, fields: str | None) -> None:
    hit = _hook(src) if fields is None else _hook(src, fields=fields)
    assert hit.constructor_replay and hit.categorical and not hit.denial_only
    evaluate_against_baseline([hit], [], _BASELINE)


@pytest.mark.parametrize("src", [
    # reducer returns a different class
    "    def __reduce_ex__(self, protocol):\n        return (Other, (dict(self),))\n",
    # extra state / args
    "    def __reduce_ex__(self, protocol):\n        return (Carrier, (dict(self),), self.state)\n",
    "    def __reduce_ex__(self, protocol):\n        return (Carrier, (dict(self), 1))\n",
    "    def __reduce_ex__(self, protocol):\n        return (Carrier, (load(self),))\n",
    "    def __reduce_ex__(self, protocol):\n        return (Carrier, (dict(self, extra=1),))\n",
    "    def __reduce_ex__(self, protocol):\n        return (Carrier, ())\n",
    "    def __reduce_ex__(self, protocol):\n        self.x = 1\n        return (Carrier, (dict(self),))\n",
    "    def __reduce_ex__(self, protocol=2):\n        return (Carrier, (dict(self),))\n",
    "    @staticmethod\n    def __reduce__(self):\n        return (Carrier, (dict(self),))\n",
    # deepcopy that mutates, returns a non-constructor, or registers wrongly
    "    def __deepcopy__(self, memo):\n        return self\n",
    "    def __deepcopy__(self, memo):\n        return Other(dict(self))\n",
    "    def __deepcopy__(self, memo):\n        self.touched = True\n        return Carrier(dict(self))\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(dict(self))\n        memo[id(self)] = other\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(dict(self))\n        memo[id(self)] = frozen\n        return other\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(dict(self))\n        frozen.x = 1\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        return Carrier(x := 1)\n",
    "    def __getstate__(self):\n        return {}\n",
    "    async def __deepcopy__(self, memo):\n        return Carrier()\n",
    # the reducer projection is bare ``self`` rather than a field or a call on one
    "    def __reduce__(self):\n        return (Carrier, (self,))\n",
    # deepcopy without memo registration, or with constructor arguments that
    # are not copies of self
    "    def __deepcopy__(self, memo):\n        return Carrier(deepcopy(dict(self), memo))\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(load_from_disk(GLOBAL_STATE))\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier()\n        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(dict(self), mode=1)\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(deepcopy(GLOBAL_STATE, memo))\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier({k: load(v) for k, v in self.items()})\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier({k: deepcopy(v, memo) for k, v in self.items() if k})\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier({k: deepcopy(v, memo) for k, v in other.items()})\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
    "    def __deepcopy__(self, memo):\n        frozen = Carrier(deepcopy(dict(self), {}))\n"
    "        memo[id(self)] = frozen\n        return frozen\n",
])
def test_near_miss_replay_hooks_stay_hard_zero(src: str) -> None:
    hit = _hook(src)
    assert not hit.constructor_replay and not hit.categorical
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        evaluate_against_baseline([hit], [], _BASELINE)


@pytest.mark.parametrize("prefix", ["dict = factory\n", "from custom import tuple\n", "from custom import *\n"])
def test_rebound_builtin_does_not_prove_replay(prefix: str) -> None:
    hits, _ = scan_source(
        rel_path="x.py",
        text=prefix + "class Carrier:\n    def __reduce_ex__(self, protocol):\n        return (Carrier, (dict(self),))\n",
    )
    assert not hits[0].categorical


@pytest.mark.parametrize(
    "prefix", ["", "from custom import deepcopy\n", "from copy import deepcopy\ndeepcopy = load\n"]
)
def test_deepcopy_not_bound_to_copy_does_not_prove_replay(prefix: str) -> None:
    hit = _hook(
        "    def __deepcopy__(self, memo):\n        frozen = Carrier(deepcopy(dict(self), memo))\n"
        "        memo[id(self)] = frozen\n        return frozen\n",
        prefix=prefix,
    )
    assert not hit.constructor_replay


def test_replay_owner_is_the_enclosing_class() -> None:
    hits, _ = scan_source(
        rel_path="x.py",
        text="class A:\n    class B:\n        def __reduce__(self):\n            return (A, (dict(self),))\n",
    )
    assert not hits[0].constructor_replay


_REDUCE_ITEMS = "    def __reduce__(self):\n        return (Carrier, (self.items,))\n"
_DEEPCOPY_TWO = (
    "    def __deepcopy__(self, memo):\n        frozen = Carrier({args})\n"
    "        memo[id(self)] = frozen\n        return frozen\n"
)


@pytest.mark.parametrize("src,fields", [
    # a declared field is not replayed
    (_REDUCE_ITEMS, _TWO_FIELDS),
    (_DEEPCOPY_TWO.format(args="self.items"), _TWO_FIELDS),
    # whole-self view of a class with two fields, or with none
    ("    def __reduce__(self):\n        return (Carrier, (dict(self),))\n", _TWO_FIELDS),
    ("    def __reduce__(self):\n        return (Carrier, (dict(self),))\n", ""),
    # fields out of declaration order, or one twice
    (_DEEPCOPY_TWO.format(args="self.rows, self.items"), _TWO_FIELDS),
    (_DEEPCOPY_TWO.format(args="self.items, self.items"), _TWO_FIELDS),
    # projected attribute is not a declared field
    ("    def __reduce__(self):\n        return (Carrier, (self.other,))\n", "    items: tuple\n"),
    # self.__dict__ / vars(self) / dunder fields
    ("    def __reduce__(self):\n        return (Carrier, (self.__dict__,))\n", "    items: tuple\n"),
    ("    def __reduce__(self):\n        return (Carrier, (dict(self.__dict__),))\n", "    items: tuple\n"),
    ("    def __reduce__(self):\n        return (Carrier, (vars(self),))\n", "    items: tuple\n"),
    (_DEEPCOPY_TWO.format(args="deepcopy(self.__dict__, memo)"), "    items: tuple\n"),
    ("    def __reduce__(self):\n        return (Carrier, (self.__dict__,))\n", "    __dict__: dict\n"),
    # fields not derivable: non-literal or disagreeing __slots__, field(init=...)
    (_REDUCE_ITEMS, "    __slots__ = make_slots()\n"),
    (_REDUCE_ITEMS, "    __slots__ = ('items', 'rows')\n    items: tuple\n"),
    (_REDUCE_ITEMS, "    items: tuple = field(init=False)\n"),
])
def test_replay_must_cover_every_declared_field(src: str, fields: str) -> None:
    hit = _hook(src, fields=fields)
    assert not hit.constructor_replay and not hit.categorical
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        evaluate_against_baseline([hit], [], _BASELINE)


@pytest.mark.parametrize("header,ok", [
    ("from dataclasses import dataclass\nfrom typing import final\n@final\n@dataclass(frozen=True, slots=True)\nclass Carrier:\n", True),
    ("from collections.abc import Mapping\nclass Carrier(Mapping[str, int]):\n", True),
    ("class Carrier(object):\n", True),
    ("class Base:\n    lead: int\nclass Carrier(Base):\n", None),
    ("from elsewhere import Base\nclass Carrier(Base):\n", False),
    ("from elsewhere import Mapping\nclass Carrier(Mapping):\n", False),
    ("import attrs\n@attrs.define\nclass Carrier:\n", False),
    ("@register\nclass Carrier:\n", False),
    ("class Carrier(metaclass=Meta):\n", False),
    ("def factory():\n    class Carrier:\n", False),
])
def test_declared_fields_fail_closed_when_not_derivable(header: str, ok: bool | None) -> None:
    indent = "    " * (header.count("def factory") + 1)
    body = f"{indent}items: tuple\n{indent}def __reduce__(self):\n{indent}    return (Carrier, (self.items,))\n"
    hits, _ = scan_source(rel_path="x.py", text=header + body)
    (hit,) = hits
    # ``None``: the same-module base declares ``lead``, which replaying only ``items`` omits.
    assert hit.constructor_replay is bool(ok)


def test_same_module_base_fields_are_replayed_first() -> None:
    text = (
        "class Base:\n    lead: int\nclass Carrier(Base):\n    items: tuple\n"
        "    def __deepcopy__(self, memo):\n        frozen = Carrier(self.lead, self.items)\n"
        "        memo[id(self)] = frozen\n        return frozen\n"
    )
    (hit,) = scan_source(rel_path="x.py", text=text)[0]
    assert hit.constructor_replay


@pytest.mark.parametrize("stmt,kinds", [
    ("    __reduce__ = _r\n", ["__reduce__"]),
    ("    __deepcopy__ = _deep\n", ["__deepcopy__"]),
    ("    __copy__ = None\n", ["__copy__"]),
    ("    __deepcopy__ = None\n", ["__deepcopy__"]),
    ("    __getstate__: Callable = _state\n", ["__getstate__"]),
    ("    __reduce__, other = _r, 1\n", ["__reduce__"]),
    ("    __reduce__ = __reduce_ex__ = None\n", ["__reduce__", "__reduce_ex__"]),
    ("    __reduce__ = NONE\n", ["__reduce__"]),
    ("    __reduce_ex__: None\n", ["__reduce_ex__"]),
    ("    from helpers import __reduce__\n", ["__reduce__"]),
    ("    for __setstate__ in (_s,):\n        pass\n", ["__setstate__"]),
])
def test_assignment_bound_hooks_are_hits_and_never_categorical(stmt: str, kinds: list[str]) -> None:
    hits, residual = scan_source(rel_path="x.py", text="class Carrier:\n    items: tuple\n" + stmt)
    assert residual is None
    assert sorted(h.kind for h in hits) == kinds
    assert not any(h.categorical for h in hits)
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        evaluate_against_baseline(hits, [], _BASELINE)


@pytest.mark.parametrize("stmt", ["    __reduce__ = None\n", "    __reduce_ex__: None = None\n"])
def test_none_reduction_seal_is_a_denial(stmt: str) -> None:
    (hit,) = scan_source(rel_path="x.py", text="class Carrier:\n" + stmt)[0]
    assert hit.denial_only and hit.categorical
    evaluate_against_baseline([hit], [], _BASELINE)


@pytest.mark.parametrize("tail", [
    "Carrier.__reduce__ = _r\n",
    "Carrier.__deepcopy__ = None\n",
    "setattr(Carrier, '__reduce_ex__', _r)\n",
    "def install(cls):\n    cls.__getstate__ = _state\n",
])
def test_hooks_installed_on_a_class_object_are_hits(tail: str) -> None:
    hits, residual = scan_source(rel_path="x.py", text="class Carrier:\n    pass\n" + tail)
    assert residual is None
    assert len(hits) == 1 and not hits[0].categorical
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        evaluate_against_baseline(hits, [], _BASELINE)
