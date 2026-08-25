"""Carrier pickle/copy lifecycle-hook curtain (carrier-lifecycle hard-zero detector).

Scanner: ``scripts/inventory_carrier_lifecycle_hooks.py``.
Baseline: ``tests/data/carrier_lifecycle_hooks_baseline.json``.

Hard-zero unauthorized ``__copy__`` / ``__deepcopy__`` / ``__getstate__`` /
``__setstate__`` / ``__reduce__`` / ``__reduce_ex__`` / ``__getnewargs__*`` /
``copyreg`` hooks on the semantic cone (core+substrate). Tip allowlist is
exactly FrozenDict/FrozenList hooks (shrink-only). Does not authorize pickle
as a LawVM codec (PY-002).
"""

import argparse
import json
from pathlib import Path

import pytest

from scripts.inventory_carrier_lifecycle_hooks import (
    CarrierLifecycleHookCurtainError,
    LifecycleHookHit,
    baseline_payload,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    scan_source,
    scan_tree,
    unauthorized_hits,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = _REPO_ROOT / "tests/data/carrier_lifecycle_hooks_baseline.json"


class TestCarrierLifecycleHookCurtain:
    def test_no_hard_zero_residuals(self) -> None:
        _hits, residuals = scan_tree(repo_root=_REPO_ROOT)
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
        hits, residuals = scan_tree(repo_root=_REPO_ROOT)
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        allow_raw = baseline.get("allowlisted_sites", [])
        assert isinstance(allow_raw, list)
        assert len(allow_raw) == 3
        assert unauthorized_hits(hits, {str(s) for s in allow_raw}) == []

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = scan_tree(repo_root=_REPO_ROOT)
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


def _update_baseline() -> None:
    hits, residuals = scan_tree(repo_root=_REPO_ROOT)
    if hard_zero_residuals(residuals):
        raise SystemExit(
            f"Refusing to bank residuals: {hard_zero_residuals(residuals)!r}"
        )
    note_by_kind = {
        ("src/lawvm/core/frozen_values.py", "FrozenDict", "__deepcopy__"): (
            "Immutable dict subclass; deep-copies and re-closes nested "
            "containers through _freeze_value."
        ),
        ("src/lawvm/core/frozen_values.py", "FrozenDict", "__reduce_ex__"): (
            "Reconstruction via (FrozenDict, (dict(self),)); does NOT admit "
            "pickle as a LawVM integrity/codec path (PY-002)."
        ),
        ("src/lawvm/core/provenance_graph.py", "FrozenList", "__deepcopy__"): (
            "Immutable list subclass; deep-copies elements."
        ),
    }
    notes = {
        hit.site_key: note_by_kind[(hit.path, hit.class_name or "<module>", hit.kind)]
        for hit in hits
        if (hit.path, hit.class_name or "<module>", hit.kind) in note_by_kind
    }
    expected = set(notes)
    current = {h.site_key for h in hits}
    unexpected = sorted(current - expected)
    if unexpected:
        raise SystemExit(
            "Refusing to bank unexpected lifecycle hooks:\n  "
            + "\n  ".join(unexpected)
        )
    payload = baseline_payload(hits, site_notes=notes)
    _BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    allow = payload["allowlisted_sites"]
    assert isinstance(allow, list)
    print(f"Wrote {len(allow)} sites to {_BASELINE_PATH}")


def test_baseline_updater_accepts_the_current_known_hook_set(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The maintenance path must recognize the same exact hooks as the gate."""

    output = tmp_path / "carrier_lifecycle_hooks.json"
    monkeypatch.setattr("tests.test_carrier_lifecycle_hooks_ratchet._BASELINE_PATH", output)

    _update_baseline()

    payload = json.loads(output.read_text(encoding="utf-8"))
    hits, _ = scan_tree(repo_root=_REPO_ROOT)
    assert payload["allowlisted_sites"] == sorted(h.site_key for h in hits)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
