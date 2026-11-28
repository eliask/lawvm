"""Monotone fail-loud ratchet gate (audit registry EV-08).

Enforces "no NEW non-test broad `except Exception` / bare `except:` that silently
swallows the error without re-raising or emitting a named typed diagnostic/
finding" over ``src/lawvm/{core,finland}`` — the least-operationalized arm of the
§1.10 fail-loud invariant. Mirrors the proven ``tests/test_regex_ratchet.py``
shape: a committed per-file baseline (``tests/data/fail_loud_ratchet_baseline.json``)
that may only FALL; a NEW un-waived silent-swallow trips the gate.

Classification (see ``scripts/inventory_control_flow_smells.py``):
  - A handler is *broad* if it is ``except:`` (bare) or catches ``Exception`` /
    ``BaseException`` (a narrowly-typed handler is never counted).
  - A broad handler is *owned* (NOT a silent swallow) if its body re-raises (any
    ``raise``) OR constructs/calls a named typed diagnostic/finding/failure/
    residual/pathology/… — i.e. the error becomes a typed, production-visible
    fact, not a swallowed return/continue/pass.
  - An inline ``# lawvm-failloud: <reason>`` waiver (on the ``except`` line or the
    line directly above) clears a deliberately-silent site.

This remains a monotone ratchet, not permission to hide failures. The historical
baseline was 65 broad-swallow sites; the current committed scope is zero after
typed-carrier and narrow-boundary closures. The gate still forbids adding a new
unowned broad swallow.
"""
import functools
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_fail_loud_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT_PATH = _REPO_ROOT / "scripts" / "inventory_control_flow_smells.py"
_CORE_FAIL_LOUD_BASELINE_PATH = (
    _REPO_ROOT / "tests/data/core_fail_loud_ratchet_baseline.json"
)

def _load_inventory_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "lawvm_inventory_control_flow_smells", _SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_INV = _load_inventory_module()


def _load_baseline() -> dict[str, Any]:
    path = _REPO_ROOT / _INV.FAIL_LOUD_BASELINE_PATH
    assert path.exists(), (
        f"Missing fail-loud ratchet baseline at {path}. Generate it with "
        "`uv run python scripts/inventory_control_flow_smells.py "
        "--ratchet failloud --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _load_core_baseline() -> dict[str, Any]:
    assert _CORE_FAIL_LOUD_BASELINE_PATH.exists(), (
        f"Missing core fail-loud baseline at {_CORE_FAIL_LOUD_BASELINE_PATH}. "
        "Generate with "
        "`uv run python tests/test_fail_loud_ratchet.py --update-core-baseline`."
    )
    return json.loads(_CORE_FAIL_LOUD_BASELINE_PATH.read_text(encoding="utf-8"))


def _scan_core_fail_loud_unwaived_counts() -> dict[str, int]:
    core_root = _REPO_ROOT / "src/lawvm/core"
    counts: dict[str, int] = {}
    for path in sorted(core_root.rglob("*.py")):
        rel = str(path.relative_to(_REPO_ROOT))
        records = _INV.scan_file_fail_loud_sites(rel, path.read_text(encoding="utf-8"))
        unwaived = sum(1 for record in records if record["counts"])
        if unwaived:
            counts[rel] = unwaived
    return counts


# ---------------------------------------------------------------------------
# The monotone ratchet
# ---------------------------------------------------------------------------


@functools.cache
def _scan_all_scope() -> dict[str, Any]:
    return _INV.scan_fail_loud_ratchet(_REPO_ROOT, scope="all")


@functools.cache
def _scan_default_scope() -> dict[str, Any]:
    return _INV.scan_fail_loud_ratchet(_REPO_ROOT)


class TestFailLoudRatchet:
    def test_repository_observation_scope_is_explicit_and_non_authorizing(self) -> None:
        files = _INV.iter_scanned_files(_REPO_ROOT, scope="all")
        assert "src/lawvm/tools/accepted_unit_audit.py" in files
        assert files
        assert all("/tests/" not in f"/{path}" for path in files)
        state = _scan_all_scope()
        assert state["scope"] == "all"
        assert state["scanned_file_count"] == len(files)

    def test_repository_scope_cannot_rewrite_scoped_baseline(self) -> None:
        with pytest.raises(SystemExit) as excinfo:
            _INV.main(
                [
                    "--ratchet",
                    "failloud",
                    "--scope",
                    "all",
                    "--update-baseline",
                ]
            )
        assert excinfo.value.code == 2

    def test_repository_wide_source_scope_has_no_unowned_broad_handlers(self) -> None:
        """The observation scope is a live guard for every production package.

        The committed ratchet baseline remains scoped to ``core_finland``; this
        assertion separately pins the stronger repository-wide source result so
        a new unowned handler cannot hide outside the baseline's historical
        scope.
        """
        state = _scan_all_scope()
        assert state["total_unwaived"] == 0
        assert state["unwaived_counts"] == {}

    def test_estonia_replay_source_pathology_handlers_are_explicitly_owned(self) -> None:
        records = _INV.scan_file_fail_loud_sites(
            "src/lawvm/estonia/replay.py",
            (_REPO_ROOT / "src/lawvm/estonia/replay.py").read_text(
                encoding="utf-8"
            ),
        )
        assert len(records) == 8
        assert sum(1 for record in records if record["waived"]) == 8
        assert not any(record["counts"] for record in records)

    def test_fi_anchor_manifest_named_projection_statuses_are_live(self) -> None:
        source_path = _REPO_ROOT / "src/lawvm/tools/fi_anchor_manifest.py"
        source = source_path.read_text(encoding="utf-8")
        records = _INV.scan_file_fail_loud_sites(
            "src/lawvm/tools/fi_anchor_manifest.py", source
        )
        for rule_id in (
            "fi_anchor_manifest_cnf_projection_error",
            "fi_anchor_manifest_plan_snapshot_error",
            "fi_anchor_manifest_anchor_score_error",
        ):
            assert rule_id in source
        assert len(records) == 9
        assert sum(1 for record in records if record["waived"]) == 3

    def test_build_and_freshness_typed_error_carriers_are_live(self) -> None:
        expected = {
            "src/lawvm/tools/build.py": 4,
            "src/lawvm/tools/freshness.py": 5,
            "src/lawvm/tools/parse_bench.py": 1,
            "src/lawvm/tools/uk_bench.py": 7,
            "src/lawvm/tools/bench.py": 7,
            "src/lawvm/tools/evidence.py": 11,
            "src/lawvm/tools/build_index_db.py": 6,
            "src/lawvm/tools/fi_he_ir_compare.py": 6,
            "src/lawvm/tools/audit.py": 2,
            "src/lawvm/tools/fi_parse_corpus.py": 5,
            "src/lawvm/tools/no_anchor_manifest.py": 3,
            "src/lawvm/tools/seeded_fault_study.py": 5,
        }
        for rel_path, waived_count in expected.items():
            source = (_REPO_ROOT / rel_path).read_text(encoding="utf-8")
            records = _INV.scan_file_fail_loud_sites(rel_path, source)
            assert records
            assert sum(1 for record in records if record["waived"]) == waived_count

    def test_fi_parse_corpus_row_failure_rules_are_live(self) -> None:
        source_path = _REPO_ROOT / "src/lawvm/tools/fi_parse_corpus.py"
        source = source_path.read_text(encoding="utf-8")
        records = _INV.scan_file_fail_loud_sites(
            "src/lawvm/tools/fi_parse_corpus.py", source
        )
        for rule_id in (
            "fi_parse_corpus_load_failure",
            "fi_parse_corpus_coverage_parse_failure",
            "fi_parse_corpus_xml_gold_failure",
            "fi_parse_corpus_resume_probe_failure",
            "fi_parse_corpus_adjudication_failure",
        ):
            assert rule_id in source
        assert len(records) == 5
        assert sum(1 for record in records if record["waived"]) == 5

    def test_no_new_silent_broad_except(self) -> None:
        baseline = _load_baseline()
        state = _scan_default_scope()
        baseline_counts: dict[str, int] = baseline["unwaived_counts"]
        current_counts: dict[str, int] = state["unwaived_counts"]

        increases: list[str] = []
        for rel, count in sorted(current_counts.items()):
            allowed = baseline_counts.get(rel, 0)
            if count > allowed:
                increases.append(
                    f"  {rel}: {count} un-waived silent broad-except handlers "
                    f"(baseline {allowed}, +{count - allowed})"
                )

        if increases:
            pytest.fail(
                "\n[FAIL-LOUD RATCHET] NEW un-waived broad `except Exception` / "
                "bare `except:` that silently swallows the error:\n"
                + "\n".join(increases)
                + "\n\nA broad handler must either:\n"
                "  (1) re-raise (the error is a programming bug / not owned here), "
                "or\n"
                "  (2) emit a NAMED typed diagnostic/finding/failure/residual on "
                "the handler (the error becomes a production-visible typed fact), "
                "or\n"
                "  (3) narrow the caught type (`except ValueError`), or\n"
                "  (4) if the silent swallow is genuinely intentional, mark it "
                "`# lawvm-failloud: <reason>` on the `except` line.\n"
                "See notes/LAWVM_AUDIT_INVARIANT_REGISTRY.md row EV-08."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        state = _scan_default_scope()
        baseline_counts: dict[str, int] = baseline["unwaived_counts"]
        current_counts: dict[str, int] = state["unwaived_counts"]

        decreases: list[str] = []
        for rel, allowed in sorted(baseline_counts.items()):
            count = current_counts.get(rel, 0)
            if count < allowed:
                decreases.append(
                    f"  {rel}: now {count} un-waived (baseline {allowed}, "
                    f"-{allowed - count})"
                )

        if decreases:
            pytest.fail(
                "\n[FAIL-LOUD RATCHET] The un-waived silent broad-except count "
                "DROPPED — good work, but the baseline must be lowered to lock the "
                "gain in:\n"
                + "\n".join(decreases)
                + "\n\nRegenerate and commit the baseline:\n"
                "  uv run python scripts/inventory_control_flow_smells.py "
                "--ratchet failloud --update-baseline\n"
                "(the baseline is a one-way ratchet; it may only ever fall)."
            )

    def test_total_unwaived_matches_baseline_invariant(self) -> None:
        baseline = _load_baseline()
        state = _scan_default_scope()
        assert baseline["total_unwaived"] == sum(
            baseline["unwaived_counts"].values()
        ), "Baseline total_unwaived is inconsistent with its per-file counts."
        assert state["total_unwaived"] <= baseline["total_unwaived"], (
            f"Total un-waived silent broad-except {state['total_unwaived']} "
            f"exceeds baseline {baseline['total_unwaived']}."
        )

    def test_core_cone_fail_loud_ratchet(self) -> None:
        """Core-only EV-08 monotone ratchet (ladder step 3).

        Reuses ``scan_file_fail_loud_sites`` over ``src/lawvm/core`` only.
        Target is hard zero; current debt is frozen in
        ``tests/data/core_fail_loud_ratchet_baseline.json``.
        """
        baseline = _load_core_baseline()
        baseline_counts: dict[str, int] = baseline["unwaived_counts"]
        current_counts = _scan_core_fail_loud_unwaived_counts()

        increases = [
            f"  {rel}: {count} un-waived (baseline {baseline_counts.get(rel, 0)}, "
            f"+{count - baseline_counts.get(rel, 0)})"
            for rel, count in sorted(current_counts.items())
            if count > baseline_counts.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[CORE FAIL-LOUD] NEW un-waived silent broad-except in "
                "src/lawvm/core:\n"
                + "\n".join(increases)
            )

        decreases = [
            f"  {rel}: now {current_counts.get(rel, 0)} (baseline {allowed})"
            for rel, allowed in sorted(baseline_counts.items())
            if current_counts.get(rel, 0) < allowed
        ]
        if decreases:
            pytest.fail(
                "\n[CORE FAIL-LOUD] Count DROPPED — lower the core baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_fail_loud_ratchet.py "
                "--update-core-baseline"
            )

        total = baseline["total_unwaived"]
        assert isinstance(total, int)
        assert total == sum(baseline_counts.values())
        assert sum(current_counts.values()) <= total


# ---------------------------------------------------------------------------
# Guard-liveness: the scan must catch a NEW silent swallow, honor ownership /
# re-raise / waiver, and NOT flag a narrow handler. Each fixture drives the
# REAL production scan (scan_file_fail_loud_sites) — AGENTS.md §2.9.
# ---------------------------------------------------------------------------


class TestFailLoudGuardLiveness:
    _F = "src/lawvm/core/x.py"

    def _scan(self, text: str) -> list[Any]:
        return _INV.scan_file_fail_loud_sites(self._F, text)

    def test_silent_swallow_is_counted(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    except Exception:\n"
            "        return None\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["owned"] is False
        assert recs[0]["waived"] is False
        assert recs[0]["counts"] is True

    def test_bare_except_silent_swallow_is_counted(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    except:\n"
            "        pass\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["bare"] is True
        assert recs[0]["counts"] is True

    def test_reraise_is_owned_not_counted(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    except Exception:\n"
            "        raise\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["owned"] is True
        assert recs[0]["counts"] is False

    def test_named_diagnostic_emit_is_owned_not_counted(self) -> None:
        text = (
            "def f(out):\n"
            "    try:\n"
            "        risky()\n"
            "    except Exception as exc:\n"
            "        out.append(HEAcquisitionFailure(exc))\n"
            "        return None\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["owned"] is True
        assert recs[0]["counts"] is False

    def test_typed_skip_carrier_is_owned_not_counted(self) -> None:
        text = (
            "def f(out):\n"
            "    try:\n"
            "        risky()\n"
            "    except Exception as exc:\n"
            "        out.append(CensusSkip(statute_id='1/2020', reason=repr(exc)))\n"
            "        return None\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["owned"] is True
        assert recs[0]["counts"] is False

    def test_record_call_is_owned_not_counted(self) -> None:
        text = (
            "def f(self):\n"
            "    try:\n"
            "        risky()\n"
            "    except Exception as exc:\n"
            "        self.record_diagnostic(exc)\n"
            "        return None\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["owned"] is True

    def test_waiver_on_except_line_clears_site(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    except Exception:  # lawvm-failloud: best-effort telemetry only\n"
            "        return None\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["waived"] is True
        assert recs[0]["counts"] is False

    def test_waiver_on_line_above_clears_site(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    # lawvm-failloud: parsing a malformed optional cache is benign\n"
            "    except Exception:\n"
            "        return None\n"
        )
        recs = self._scan(text)
        assert len(recs) == 1
        assert recs[0]["waived"] is True

    def test_narrow_handler_is_not_a_hit(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    except ValueError:\n"
            "        return None\n"
        )
        assert self._scan(text) == []

    def test_narrow_tuple_handler_is_not_a_hit(self) -> None:
        text = (
            "def f():\n"
            "    try:\n"
            "        risky()\n"
            "    except (KeyError, OSError):\n"
            "        return None\n"
        )
        assert self._scan(text) == []

    def test_unparseable_text_yields_no_hits(self) -> None:
        text = "def f(  # broken\n    except Exception:\n        pass\n"
        assert self._scan(text) == []


def _update_core_baseline() -> None:
    counts = _scan_core_fail_loud_unwaived_counts()
    payload = {
        "_doc": (
            "Monotone core-only fail-loud ratchet baseline (ladder step 3). "
            "Counts UN-waived broad except handlers in src/lawvm/core only. "
            "Target hard zero; per-file counts may only FALL. Regenerate: "
            "uv run python tests/test_fail_loud_ratchet.py --update-core-baseline"
        ),
        "total_unwaived": sum(counts.values()),
        "unwaived_counts": counts,
    }
    _CORE_FAIL_LOUD_BASELINE_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {_CORE_FAIL_LOUD_BASELINE_PATH} (total {payload['total_unwaived']})")


if __name__ == "__main__":
    import sys

    if "--update-core-baseline" in sys.argv:
        _update_core_baseline()
