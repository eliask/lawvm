"""Carrier pickle/copy lifecycle-hook curtain (carrier-lifecycle hard-zero detector).

Scanner: ``scripts/inventory_carrier_lifecycle_hooks.py``.
Baseline: ``tests/data/carrier_lifecycle_hooks_baseline.json``.

Hard-zero unauthorized ``__copy__`` / ``__deepcopy__`` / ``__getstate__`` /
``__setstate__`` / ``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__*`` /
``copyreg`` hooks on the semantic cone (core+substrate). Tip allowlist is
exactly FrozenDict/FrozenList hooks (shrink-only). Does not authorize pickle
as a LawVM codec (PY-002).
"""

import json
from functools import cache
from pathlib import Path

import pytest

from scripts.inventory_carrier_lifecycle_hooks import (
    CarrierLifecycleHookCurtainError,
    LifecycleHookHit,
    allowlisted_site_keys,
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
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        assert len(allow_raw) == 3
        assert unauthorized_hits(hits, {str(s) for s in allow_raw}) == []

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        current = {h.site_key for h in hits}
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        banked = {str(item) for item in allow_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down Frozen* lifecycle hooks — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_allowlist_is_exactly_frozen_containers(self) -> None:
        baseline = load_baseline(_BASELINE_PATH)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        owners = {str(s).split(":")[1] for s in allow_raw}
        assert owners == {"FrozenDict", "FrozenList"}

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

    def test_exact_duplicate_hooks_use_explicit_multiplicity(self) -> None:
        hits, residual = scan_source(
            rel_path="synthetic.py",
            text=(
                "class C:\n"
                "    def __deepcopy__(self, memo): return self\n"
                "    def __deepcopy__(self, memo): return self\n"
            ),
        )
        assert residual is None
        assert len(hits) == 2 and hits[0].site_key == hits[1].site_key
        from scripts.inventory_carrier_lifecycle_hooks import site_multiplicities

        assert site_multiplicities(hits) == {hits[0].site_key: 2}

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
        assert unauthorized_hits(hits, set())
        with pytest.raises(CarrierLifecycleHookCurtainError, match="Hard-zero"):
            evaluate_against_baseline(hits, [], {"allowlisted_sites": []})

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
            evaluate_against_baseline(hits, [], {"allowlisted_sites": []})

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
            evaluate_against_baseline(hits, [], {"allowlisted_sites": []})

    def test_frozen_dict_reduce_is_not_admitted_codec_path(self) -> None:
        """Negative doc: ``__reduce_ex__`` ≠ pickle integrity/codec admission."""
        from lawvm.core.frozen_values import FrozenDict

        reduced = FrozenDict({"k": 1}).__reduce_ex__(4)
        assert reduced[0] is FrozenDict
        assert reduced[1] == ({"k": 1},)
        # Reconstruction is constructor-shaped; PY-002 still forbids retained
        # pickle artifacts and core pickle imports (see eval/pickle ratchet).


def test_baseline_updater_accepts_the_current_known_hook_set(
    tmp_path: Path,
) -> None:
    """The maintenance path must recognize the same exact hooks as the gate."""

    output = tmp_path / "carrier_lifecycle_hooks.json"
    assert inventory_main(["--update-baseline", "--baseline", str(output)]) == 0

    payload = json.loads(output.read_text(encoding="utf-8"))
    hits, _ = _scan_repo()
    assert payload["allowlisted_sites"] == allowlisted_site_keys(hits)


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
    evaluate_against_baseline(hits, residuals, {
        "allowlisted_sites": [], "allowlisted_site_multiplicities": {},
    })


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
        evaluate_against_baseline(hits, [], {"allowlisted_sites": []})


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
    assert json.loads(owned)["allowlisted_sites"] == []
    assert inventory.main(["--check", "--baseline", str(baseline)]) == 0
    assert "denial_only=1, unauthorized=0" in capsys.readouterr().out

    source.write_text('class BoundEvidence:\n    def __copy__(self):\n        return self\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="unexpected lifecycle hooks"):
        inventory.main(["--update-baseline", "--baseline", str(baseline)])
    assert baseline.read_bytes() == owned
    with pytest.raises(CarrierLifecycleHookCurtainError, match="unauthorized"):
        inventory.main(["--check", "--baseline", str(baseline)])
