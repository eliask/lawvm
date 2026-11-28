"""Manual semantic-cache census (PY-320).

Scanner: ``scripts/inventory_manual_semantic_caches.py``.
Baseline: ``tests/data/manual_semantic_caches_baseline.json``.

Shrink-only bank: module globals required; lifecycle-owned instance/local/
known_type sites may be elevated into ``banked_sites`` with ``site_notes``.
Call-scoped locals use ``call_scope_drop``; request/bundle bags expose
``clear_*`` seams. Hard-zero: parse failures. Observation residual target: 0.

One cold/warm falsifier pins the ``active_selection_cache`` local memo pattern
used by timeline compile (warm hit must equal cold ``select_active_version_ex``).
"""

import argparse
import json
from functools import cache
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_selection import (
    VersionSelectionResult,
    select_active_version_ex,
)
from scripts.inventory_manual_semantic_caches import (
    ManualCacheCurtainError,
    ManualCacheHit,
    all_site_keys,
    baseline_payload,
    default_site_note,
    evaluate_against_baseline,
    hard_zero_residuals,
    load_baseline,
    migrate_site_keys,
    module_global_hits,
    scan_source,
    scan_tree,
)

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_manual_semantic_caches_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]


@cache
def _scan_repo():
    """Scan the tree once per test module."""
    return scan_tree(_REPO_ROOT)
_BASELINE_PATH = _REPO_ROOT / "tests/data/manual_semantic_caches_baseline.json"


class TestManualSemanticCacheCurtain:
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
            "`uv run python scripts/inventory_manual_semantic_caches.py "
            "--update-baseline`."
        )
        hits, residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        evaluate_against_baseline(hits, residuals, baseline)
        assert len(module_global_hits(hits)) >= 1

    def test_baseline_only_shrinks(self) -> None:
        hits, _residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        current = all_site_keys(hits)
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        stale = sorted(banked - current)
        assert stale == [], (
            "Baseline lists paid-down banked caches — shrink it:\n  "
            + "\n  ".join(stale)
        )

    def test_new_unbanked_module_global_fails(self) -> None:
        hits = [
            ManualCacheHit(
                path="src/lawvm/core/example.py",
                module="lawvm.core.example",
                line=1,
                symbol="_FRESH_CACHE",
                scope="module",
                kind="dict_assign",
                key_type_hint="dict[str, int]",
                invalidation_hint="",
            )
        ]
        with pytest.raises(ManualCacheCurtainError, match="New unbanked"):
            evaluate_against_baseline(hits, [], {"banked_sites": [], "site_notes": {}})

    def test_observation_residual_is_zero(self) -> None:
        hits, _residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        banked_raw = baseline.get("banked_sites", [])
        assert isinstance(banked_raw, list)
        banked = {str(item) for item in banked_raw}
        observation = [h for h in hits if h.site_key not in banked]
        assert observation == [], (
            "manual-cache observation residual must be empty; elevate with "
            "clear()/call_scope_drop notes or shrink the hit:\n  "
            + "\n  ".join(h.site_key for h in observation)
        )

    def test_elevated_sites_have_notes_and_invalidation(self) -> None:
        hits, _residuals = _scan_repo()
        baseline = load_baseline(_BASELINE_PATH)
        elev_raw = baseline.get("elevated_sites", [])
        notes_raw = baseline.get("site_notes", {})
        assert isinstance(elev_raw, list)
        assert isinstance(notes_raw, dict)
        elevated = [str(item) for item in elev_raw]
        notes = {str(key): str(value) for key, value in notes_raw.items()}
        hit_by_key = {h.site_key: h for h in hits}
        for key in elevated:
            assert key in hit_by_key, f"elevated site missing from scan: {key}"
            assert notes.get(key, "").strip(), f"missing note for {key}"
            hit = hit_by_key[key]
            assert hit.invalidation_hint, (
                f"elevated {key} has no detected invalidation owner"
            )

    def test_banked_module_globals_have_invalidation_owners(self) -> None:
        """Legitimate boundary caches must keep a named clear/evict owner."""
        hits, _residuals = _scan_repo()
        for h in module_global_hits(hits):
            assert h.invalidation_hint, (
                f"banked module global {h.site_key} has no detected invalidation "
                "owner — do not mint ambient caches without clear_* lifecycle"
            )

    def test_synthetic_module_global_dict_is_detected(self) -> None:
        src = "_AMBIENT_CACHE: dict[str, int] = {}\n"
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        assert any(h.scope == "module" and h.symbol == "_AMBIENT_CACHE" for h in hits)

    def test_surface_placer_clear_caches_empties_memos(self) -> None:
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
        placer.clear_caches()
        assert placer._cache == {}
        assert placer._segment_groups_cache == {}
        assert placer._occurrence_cache == {}

    def test_preview_and_materialization_clear_seams(self) -> None:
        from lawvm.substrate.transition_graph_interlinks import (
            InterlinkTargetPreviewContext,
        )
        from lawvm.substrate.transition_graph_replay import ReplayBundle

        preview = InterlinkTargetPreviewContext(
            source_statute_id="1/2000",
            corpus=None,
        )
        preview.preview_cache["k"] = object()
        preview.clear_preview_cache()
        assert preview.preview_cache == {}

        bundle = ReplayBundle(
            statute_id="1/2000",
            engine_id="2000/1",
            title="t",
            result=None,
            lo_ops=[],
            timelines={},
            change_dates=[],
        )
        bundle.materialization_cache["k"] = object()
        bundle.clear_materialization_cache()
        assert bundle.materialization_cache == {}

    def test_local_cache_defaults_to_call_scope_drop(self) -> None:
        src = "def f():\n    plan_ref_cache: dict[int, str] = {}\n    return plan_ref_cache\n"
        hits, residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=src
        )
        assert residual is None
        local = [h for h in hits if h.symbol == "plan_ref_cache"]
        assert local and local[0].invalidation_hint == "call_scope_drop"

    def test_cache_identity_ignores_inserted_blank_lines(self) -> None:
        source = (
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
        shifted = "\n\n" + source
        original, original_residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=source
        )
        shifted_hits, shifted_residual = scan_source(
            rel_path="synthetic.py", module="synthetic", text=shifted
        )
        assert original_residual is None
        assert shifted_residual is None
        assert [hit.line for hit in original] != [hit.line for hit in shifted_hits]
        assert [hit.site_key for hit in original] == [
            hit.site_key for hit in shifted_hits
        ]

    def test_same_named_caches_in_distinct_lexical_owners_remain_distinct(self) -> None:
        hits, residual = scan_source(
            rel_path="synthetic.py",
            module="synthetic",
            text=(
                "class First:\n"
                "    def build(self):\n"
                "        value_cache: dict[str, int] = {}\n"
                "        return value_cache\n"
                "\n"
                "class Second:\n"
                "    def build(self):\n"
                "        value_cache: dict[str, int] = {}\n"
                "        return value_cache\n"
            ),
        )
        assert residual is None
        caches = [hit for hit in hits if hit.symbol == "value_cache"]
        assert len(caches) == 2
        assert {hit.owner for hit in caches} == {"First.build", "Second.build"}
        assert len({hit.site_key for hit in caches}) == 2
        assert all(":value_cache:dict_assign" in hit.site_key for hit in caches)
        assert all("ast=" in hit.site_key for hit in caches)

    def test_unique_same_cardinality_body_replacement_changes_identity(self) -> None:
        first, residual = scan_source(
            rel_path="synthetic.py",
            module="synthetic",
            text="def build():\n    value_cache: dict[str, int] = {}\n",
        )
        second, second_residual = scan_source(
            rel_path="synthetic.py",
            module="synthetic",
            text="def build():\n    value_cache: dict[str, int] = dict()\n",
        )
        assert residual is None and second_residual is None
        assert len(first) == len(second) == 1
        assert first[0].site_key != second[0].site_key
        assert "ast=" in first[0].site_key and "ast=" in second[0].site_key

    def test_same_owner_structural_duplicates_use_ast_fingerprint(self) -> None:
        hits, residual = scan_source(
            rel_path="synthetic.py",
            module="synthetic",
            text=(
                "def build():\n"
                "    value_cache: dict[str, int] = {}\n"
                "    value_cache = dict()\n"
                "    return value_cache\n"
            ),
        )
        assert residual is None
        caches = [hit for hit in hits if hit.symbol == "value_cache"]
        assert len(caches) == 2
        assert len({hit.site_key for hit in caches}) == 2
        assert all("ast=" in hit.site_key for hit in caches)

    def test_identical_duplicates_cannot_pass_a_one_key_baseline(self) -> None:
        """A line-free identity still needs explicit duplicate accounting."""

        hits, residual = scan_source(
            rel_path="synthetic.py",
            module="synthetic",
            text=(
                "def build():\n"
                "    value_cache: dict[str, int] = {}\n"
                "    value_cache: dict[str, int] = {}\n"
            ),
        )
        assert residual is None
        caches = [hit for hit in hits if hit.symbol == "value_cache"]
        assert len(caches) == 2
        assert caches[0].site_key == caches[1].site_key

        key = caches[0].site_key
        one_key_baseline: dict[str, object] = {
            "banked_sites": [key],
            "site_notes": {key: "synthetic duplicate witness"},
        }
        with pytest.raises(
            ManualCacheCurtainError,
            match="identity multiplicity mismatch",
        ):
            evaluate_against_baseline(hits, [], one_key_baseline)

        counted = baseline_payload(
            caches,
            elevated_sites=[key],
            site_notes={key: "synthetic duplicate witness"},
        )
        assert counted["banked_site_multiplicities"] == {key: 2}
        evaluate_against_baseline(caches, [], counted)

    def test_legacy_line_key_migrates_using_line_only_as_evidence(self) -> None:
        hits, residual = scan_source(
            rel_path="synthetic.py",
            module="synthetic",
            text=(
                "def build():\n"
                "    value_cache: dict[str, int] = {}\n"
                "    return value_cache\n"
            ),
        )
        assert residual is None
        assert len(hits) == 1
        legacy = f"synthetic.py:{hits[0].line}:local:value_cache"
        assert migrate_site_keys([legacy], hits) == [hits[0].site_key]

    def test_baseline_updater_preserves_legacy_elevated_owners(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """The v1→v2 updater must not erase any owner in the elevation bank."""

        hits, _residuals = _scan_repo()
        current_by_key = {hit.site_key: hit for hit in hits}
        baseline = load_baseline(_BASELINE_PATH)

        def legacy_key(key: str) -> str:
            hit = current_by_key[key]
            return f"{hit.path}:{hit.line}:{hit.scope}:{hit.symbol}"

        legacy = dict(baseline)
        banked_raw = baseline["banked_sites"]
        elevated_raw = baseline["elevated_sites"]
        notes_raw = baseline["site_notes"]
        assert isinstance(banked_raw, list)
        assert isinstance(elevated_raw, list)
        assert isinstance(notes_raw, dict)
        # The loader is fail-closed on schema version; exercise migration of
        # the pre-fingerprint identity under the current exact schema instead.
        legacy["schema_version"] = 3
        legacy["banked_sites"] = [legacy_key(str(key)) for key in banked_raw]
        legacy["elevated_sites"] = [legacy_key(str(key)) for key in elevated_raw]
        legacy["site_notes"] = {
            legacy_key(str(key)): value for key, value in notes_raw.items()
        }
        output = tmp_path / "manual_semantic_caches.json"
        output.write_text(json.dumps(legacy), encoding="utf-8")
        monkeypatch.setattr(
            "tests.test_manual_semantic_caches_ratchet._BASELINE_PATH", output
        )

        _update_baseline()

        migrated = load_baseline(output)
        migrated_elevated = migrated["elevated_sites"]
        assert isinstance(migrated_elevated, list)
        assert sorted(str(key) for key in migrated_elevated) == sorted(str(key) for key in elevated_raw)
        assert all(str(key) in current_by_key for key in migrated_elevated)
        assert all(":line:" not in str(key) for key in migrated_elevated)

    def test_active_selection_cache_cold_warm_parity(self) -> None:
        """Local memo pattern from timeline compile: warm == cold (PY-320).

        Mirrors ``active_selection_cache`` in ``timeline.compile`` without
        touching the FI apply waist. Caching is safe only if a second lookup
        returns the same ``VersionSelectionResult`` as a fresh select.
        """
        address = LegalAddress(path=(("section", "1"),))
        timeline = ProvisionTimeline(
            address=address,
            versions=(
                ProvisionVersion(
                    effective="2024-01-01",
                    enacted="2023-12-01",
                    content=IRNode(
                        kind=IRNodeKind.SECTION, label="1", text="Selected text."
                    ),
                ),
            ),
        )
        active_selection_cache: dict[
            LegalAddress, dict[str, VersionSelectionResult]
        ] = {}

        def _select_active_cached(
            tl: ProvisionTimeline, effective: str
        ) -> VersionSelectionResult:
            address_cache = active_selection_cache.get(tl.address)
            cached = (
                address_cache.get(effective) if address_cache is not None else None
            )
            if cached is not None:
                return cached
            selected = select_active_version_ex(
                tl,
                effective,
                query_type="governing",
                territory=None,
            )
            if address_cache is None:
                active_selection_cache[tl.address] = {effective: selected}
            else:
                address_cache[effective] = selected
            return selected

        active_selection_cache.clear()
        cold = _select_active_cached(timeline, "2024-06-01")
        warm = _select_active_cached(timeline, "2024-06-01")
        direct = select_active_version_ex(
            timeline,
            "2024-06-01",
            query_type="governing",
            territory=None,
        )
        assert cold == warm == direct
        assert cold.version is not None
        assert address in active_selection_cache


def _update_baseline() -> None:
    hits, _residuals = _scan_repo()
    existing = load_baseline(_BASELINE_PATH) if _BASELINE_PATH.exists() else {}
    elev_raw = existing.get("elevated_sites", [])
    notes_raw = existing.get("site_notes", {})
    elevated = (
        migrate_site_keys([str(k) for k in elev_raw], hits)
        if isinstance(elev_raw, list)
        else []
    )
    notes: dict[str, str] = {}
    if isinstance(notes_raw, dict):
        for raw_key, raw_value in notes_raw.items():
            migrated = migrate_site_keys([str(raw_key)], hits)
            if migrated:
                notes[migrated[0]] = str(raw_value)
    for h in hits:
        if h.scope == "module" or h.site_key in elevated:
            notes.setdefault(h.site_key, default_site_note(h))
    payload = baseline_payload(hits, site_notes=notes, elevated_sites=elevated)
    _BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    banked = payload["banked_sites"]
    assert isinstance(banked, list)
    print(f"Wrote {len(banked)} banked sites to {_BASELINE_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--update-baseline", action="store_true")
    args = parser.parse_args()
    if args.update_baseline:
        _update_baseline()
    else:
        raise SystemExit("pass --update-baseline")
