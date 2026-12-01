import builtins
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from pathlib import Path
from shutil import copyfile
from typing import Any, cast

import pytest


@pytest.fixture(autouse=True)
def _isolate_gate_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Do not inherit the outer gate's child account into batch tests.

    The canonical gate exports its own junit/run/timing environment to every
    pytest child. ``run_shard_batch`` would then parse the outer run's junit
    for the synthetic shards instead of the test's fake child output.
    """

    for name in (
        "LAWVM_CI_JUNIT_DIR",
        "LAWVM_CI_TIMING_HISTORY_JSONL",
        "LAWVM_CI_PARALLEL_SHARDS",
        "LAWVM_CI_BATCH_CHILD",
        "LAWVM_CI_ALLOW_BASELINE_REDS",
        "LAWVM_PYTEST_WORKERS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(
        "LAWVM_CI_TIMING_RUN_ID",
        f"ci-shards-{tmp_path.name}",
    )


def _load_test_shard_module():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "test_shard.py"
    spec = importlib.util.spec_from_file_location("lawvm_test_shard_script", script_path)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # ``dataclasses`` resolves postponed annotations through sys.modules;
    # register this explicitly-loaded script like a normal import.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _ci_sharded_default_bounded_shards() -> list[str]:
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "ci_sharded.sh"
    groups_match = re.search(
        r'^DEFAULT_SHARD_GROUPS="([^"]+)"$',
        script_path.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    assert groups_match is not None
    module = _load_test_shard_module()
    return module.expand_shard_names(groups_match.group(1).split())


def _ci_sharded_static_check_paths() -> list[str]:
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "ci_sharded.sh"
    script = script_path.read_text(encoding="utf-8")
    match = re.search(
        r"^STATIC_CHECK_PATHS=\(\n(?P<body>.*?)\n\)$",
        script,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    return [
        line.strip()
        for line in match.group("body").splitlines()
        if line.strip()
    ]


def _without_path_expanded_shards(plan: dict[str, object]) -> dict[str, object]:
    stripped = dict(plan)
    if stripped.get("blocking_paths") == []:
        stripped.pop("blocking_paths")
    elif "blocking_paths" in stripped:
        blocking = cast(list[dict[str, Any]], stripped["blocking_paths"])
        stripped["blocking_paths"] = [
            {key: value for key, value in item.items() if key != "expanded_shards"}
            for item in blocking
        ]
    paths = cast(list[dict[str, Any]], plan["paths"])
    stripped["paths"] = [
        {key: value for key, value in item.items() if key != "expanded_shards"}
        for item in paths
    ]
    return stripped


CORE_EXECUTION_SHARDS_SORTED = [
    "core_compile_projection",
    "core_discipline_gates",
    "core_ir_contracts",
    "core_materialization_invariants",
    "core_replay_timeline",
    "core_surface_semantic",
    "core_tree_apply",
    "producer_closed_owners",
]

ESTONIA_EXECUTION_SHARDS = [
    "estonia_sources",
    "estonia_replay_semantics",
    "estonia_replay_logic",
]

FINLAND_EXECUTION_SHARDS = [
    "finland_sources",
    "finland_parse_payload",
    "finland_replay_compile",
    "finland_replay_grafter",
    "finland_replay_products_core",
    "finland_replay_products_support",
    "finland_replay_rules",
]

FINLAND_EXECUTION_SHARDS_SORTED = sorted(FINLAND_EXECUTION_SHARDS)

EVIDENCE_EXECUTION_SHARDS = [
    "evidence_claims",
    "evidence_core",
    "evidence_reports",
]

SWEDEN_EXECUTION_SHARDS = [
    "sweden_fetch",
    "sweden_misc",
]

TOOLS_EXECUTION_SHARDS_SORTED = [
    "tools_audit_blame",
    "tools_audit_release",
    "tools_audit_restructure",
    "tools_bench_inventory",
    "tools_cli_debug",
    "tools_cli_debug_hotspot",
    "tools_cli_oracle",
    "tools_runtime_io",
]


def test_test_shard_validate_is_clean() -> None:
    module = _load_test_shard_module()

    assert module.validate() == 0


def test_test_collection_manifest_is_current_and_complete() -> None:
    """Ownership census is rebuilt from the tree — no committed golden."""
    module = _load_test_shard_module()

    manifest = module.build_test_collection_manifest()
    assert len(manifest.files) == len(module._all_test_files())
    assert all(entry.path.startswith("tests/") for entry in manifest.files)
    excluded = next(
        entry
        for entry in manifest.files
        if entry.path == "tests/test_fi_citation_routing.py"
    )
    assert excluded.owner_shards == ()
    assert excluded.excluded_reason == module.EXCLUDED_TESTS["test_fi_citation_routing.py"]


def test_test_collection_manifest_rejects_stale_and_unknown_rows(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    manifest = module.build_test_collection_manifest()
    payload = manifest.to_wire()
    rows = cast(list[dict[str, object]], payload["files"])
    rows[0] = {**rows[0], "content_sha256": "0" * 64}
    rows.pop()
    payload["unexpected"] = True
    path = tmp_path / "collection.json"
    path.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n",
        encoding="utf-8",
    )

    diagnostics = module.validate_test_collection_manifest(path)
    assert len(diagnostics) == 1
    assert "unknown=unexpected" in diagnostics[0]

    payload.pop("unexpected")
    path.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n",
        encoding="utf-8",
    )
    diagnostics = module.validate_test_collection_manifest(path)
    assert any("STALE_ENTRY" in item for item in diagnostics)
    assert any("MISSING_ENTRY" in item for item in diagnostics)


def test_test_collection_manifest_cache_round_trips_under_tmp(tmp_path: Path) -> None:
    """Optional on-disk cache may exist under .tmp/; it is never a git golden."""
    module = _load_test_shard_module()
    path = tmp_path / "test_collection_manifest_v1.json"
    built = module.build_test_collection_manifest()
    built.write(path)
    assert module.validate_test_collection_manifest(path) == []
    loaded = module.load_test_collection_manifest(path)
    assert loaded.content_sha256 == built.content_sha256


def _selection_delta_tree(root: Path, source: str) -> Path:
    repo = Path(__file__).resolve().parents[1]
    (root / "scripts").mkdir(parents=True)
    (root / "tests").mkdir()
    for name in ("test_shard.py", "ci_baseline_reds.py"):
        copyfile(repo / "scripts" / name, root / "scripts" / name)
    copyfile(repo / "conftest.py", root / "conftest.py")
    (root / "pytest.ini").write_text("[pytest]\nmarkers =\n    slow\n    network\n", encoding="utf-8")
    (root / "tests" / "test_ci_shards.py").write_text(source, encoding="utf-8")
    return root


def _selection_delta_cli(old: Path, new: Path) -> subprocess.CompletedProcess[str]:
    script = Path(__file__).resolve().parents[1] / "scripts" / "test_shard.py"
    return subprocess.run(
        [sys.executable, str(script), "collection-delta", str(old), str(new), "--shard", "tools_audit_release"],
        check=False, capture_output=True, text=True, timeout=30,
    )


def test_collection_delta_observes_losses_even_when_file_already_has_a_slow_marker(tmp_path: Path) -> None:
    source = """\
import pytest

def test_becomes_slow():
    raise AssertionError("collection only")

def test_becomes_network():
    raise AssertionError("collection only")

@pytest.mark.slow
def test_already_excluded():
    raise AssertionError("collection only")

def test_neighbor():
    raise AssertionError("collection only")
"""
    marked = (source
              .replace("def test_becomes_slow", "@pytest.mark.slow\ndef test_becomes_slow")
              .replace("def test_becomes_network", "@pytest.mark.network\ndef test_becomes_network")
              .replace("def test_already_excluded", "@pytest.mark.network\ndef test_already_excluded"))
    old = _selection_delta_tree(tmp_path / "old", source)
    new = _selection_delta_tree(tmp_path / "new", marked)

    result = _selection_delta_cli(old, new)

    assert result.returncode == 0, result.stderr
    assert [line for line in result.stdout.splitlines() if line.startswith(("Lost", "Gained"))] == [
        "Lost from default: tests/test_ci_shards.py::test_becomes_network",
        "Lost from default: tests/test_ci_shards.py::test_becomes_slow",
    ]
    assert "old: shards: tools_audit_release; file resource needs: slow" in result.stdout
    assert "new: shards: tools_audit_release; file resource needs: network, slow" in result.stdout


def test_collection_delta_identical_manifests_with_identical_collection(tmp_path: Path) -> None:
    source = "def test_example():\n    raise AssertionError('collection only')\n"
    old = _selection_delta_tree(tmp_path / "old", source)
    new = _selection_delta_tree(tmp_path / "new", source)

    result = _selection_delta_cli(old, new)

    assert result.returncode == 0, result.stderr
    assert "Selected for collection: 1 -> 1" in result.stdout
    assert "No default selection delta." in result.stdout


def test_collection_delta_does_not_report_a_loss_on_collection_error(tmp_path: Path) -> None:
    source = "def test_example():\n    raise AssertionError('collection only')\n"
    old = _selection_delta_tree(tmp_path / "old", source)
    new = _selection_delta_tree(tmp_path / "new", "raise RuntimeError('broken test import')\n" + source)

    result = _selection_delta_cli(old, new)

    assert result.returncode == 2
    assert "Default collection failed" in result.stderr
    assert "RuntimeError: broken test import" in result.stderr
    assert not result.stdout


def test_test_shard_module_owns_collection_manifest_builder() -> None:
    module = _load_test_shard_module()

    assert "tools_audit_release" in module.affected_shards(["scripts/test_shard.py"])


def test_pinned_manifestation_archive_maps_to_consumer_shard() -> None:
    module = _load_test_shard_module()
    for path in (
        "tests/pinned_manifestation_archive.py",
        "tests/test_fi_maintained_checked_history.py",
        "tests/test_fi_amendment_selection_residuals.py",
    ):
        assert module.affected_shards([path]) == ["finland_sources"]


def test_test_shard_assigns_every_bounded_file_once() -> None:
    module = _load_test_shard_module()
    assignments = module.shard_assignments()
    assigned = [
        filename
        for filenames in assignments.values()
        for filename in filenames
    ]
    expected = sorted(set(module._all_test_files()) - set(module.EXCLUDED_TESTS))

    assert sorted(assigned) == expected
    assert len(assigned) == len(set(assigned))


def test_test_shard_validate_rejects_unassigned_tests(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    module = _load_test_shard_module()
    real_files = module._all_test_files()
    monkeypatch.setattr(
        module,
        "_all_test_files",
        lambda: [*real_files, "test_new_surface.py"],
    )

    assert module.validate() == 1
    captured = capsys.readouterr()
    assert "Tests not assigned to an explicit shard" in captured.err
    assert "test_new_surface.py" in captured.err


def test_test_shard_keeps_known_expensive_files_explicitly_excluded() -> None:
    module = _load_test_shard_module()

    assert module.EXCLUDED_TESTS == {
        "test_fi_citation_routing.py": "large skip-heavy/gold-style corpus route inventory",
    }


def test_test_shard_plan_is_jsonable_and_filterable() -> None:
    module = _load_test_shard_module()

    plan = module.shard_plan("norway")

    assert plan["kind"] == "lawvm_pytest_shard_plan"
    assert plan["selected"] == "norway"
    assert plan["shards"] == [
        {
            "name": "norway",
            "patterns": list(module.SHARD_PATTERNS["norway"]),
            "files": [f"tests/{filename}" for filename in module.shard_assignments()["norway"]],
            "file_count": len(module.shard_assignments()["norway"]),
        }
    ]
    assert plan["excluded_tests"] == [
        {
            "file": "tests/test_fi_citation_routing.py",
            "reason": "large skip-heavy/gold-style corpus route inventory",
        },
    ]


def test_test_shard_named_groups_expand_to_stable_shards() -> None:
    module = _load_test_shard_module()

    assert module.expand_shard_names(["frontends"]) == [
        *ESTONIA_EXECUTION_SHARDS,
        "eu",
        *FINLAND_EXECUTION_SHARDS,
        "korea_sources",
        "japan_sources",
        "new_zealand_sources",
        "new_zealand_effects",
        "new_zealand_reports",
        "norway",
        "starter",
        *SWEDEN_EXECUTION_SHARDS,
        "uk",
        "us_federal",
    ]
    assert module.expand_shard_names(["frontends", "modules", "finland"]) == [
        *ESTONIA_EXECUTION_SHARDS,
        "eu",
        *FINLAND_EXECUTION_SHARDS,
        "korea_sources",
        "japan_sources",
        "new_zealand_sources",
        "new_zealand_effects",
        "new_zealand_reports",
        "norway",
        "starter",
        *SWEDEN_EXECUTION_SHARDS,
        "uk",
        "us_federal",
        "core_discipline_gates",
        "core_ir_contracts",
        "core_tree_apply",
        "core_compile_projection",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "producer_closed_owners",
        *EVIDENCE_EXECUTION_SHARDS,
        "properties",
        "properties_timeline",
        "substrate",
        "tools_ctsf_gate",
        "tools_cli_debug_hotspot",
        "tools_cli_oracle",
        "tools_cli_debug",
        "tools_runtime_io",
        "tools_audit_restructure",
        "tools_audit_blame",
        "tools_audit_release",
        "tools_bench_inventory",
    ]


def test_ci_default_bounded_shards_cover_frontends_and_modules() -> None:
    module = _load_test_shard_module()
    default_shards = _ci_sharded_default_bounded_shards()
    expected_default_shards = sorted({
        *module.expand_shard_names(["frontends"]),
        *module.expand_shard_names(["modules"]),
    })

    assert sorted(default_shards) == expected_default_shards
    assert {
        "korea_sources",
        "new_zealand_sources",
        "new_zealand_effects",
        "new_zealand_reports",
        "us_federal",
    } <= set(default_shards)


def test_ci_static_checks_cover_uk_acquisition_scripts() -> None:
    static_paths = set(_ci_sharded_static_check_paths())

    # The core trees are always statically checked.
    assert {"src/lawvm/", "tests/"} <= static_paths

    # The UK acquisition scripts (and any other script) must be COVERED by some
    # static-check path — either listed literally or by a directory prefix. #225
    # replaced the drift-prone per-script allowlist with the ``scripts/`` glob;
    # this assertion holds for either form and encodes the real intent (the
    # scripts are ruff+ty-checked), not the literal path list.
    def _covered(path: str) -> bool:
        return any(
            path == p or (p.endswith("/") and path.startswith(p))
            for p in static_paths
        )

    for script in (
        "scripts/test_shard.py",
        "scripts/fetch_uk_affecting_acts.py",
        "scripts/uk_fetch_affecting_acts.py",
        "scripts/uk_fetch_effects.py",
        "scripts/uk_inspect_metadata_effects.py",
    ):
        assert _covered(script), f"{script} is not statically checked"


def test_ci_typecheck_resolves_declared_pdf_extra() -> None:
    script = (Path(__file__).resolve().parents[1] / "scripts" / "ci_sharded.sh").read_text(
        encoding="utf-8"
    )

    # Guarded PDF imports remain in the statically checked tree.  Keep the
    # canonical gate tied to the declared extra rather than relying on a
    # developer's accidentally pre-populated virtualenv.
    assert 'uv run --extra pdf ty check "${STATIC_CHECK_PATHS[@]}"' in script


def test_test_shard_new_zealand_group_expands_to_subshards() -> None:
    module = _load_test_shard_module()

    assert module.expand_shard_names(["new_zealand"]) == [
        "new_zealand_sources",
        "new_zealand_effects",
        "new_zealand_reports",
    ]
    assert module.affected_shards(["tests/test_new_zealand_acquisition.py"]) == [
        "new_zealand_sources"
    ]


def test_test_shard_maps_korea_acquisition_to_korea_sources() -> None:
    module = _load_test_shard_module()

    assert "korea_sources" in module.expand_shard_names(["frontends"])
    assert module.affected_shards(["tests/test_korea_acquisition.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_legalize.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_observed_index.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_observed_state.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_source_benchmark.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_stream_mirror.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_replay.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_replay_benchmark.py"]) == ["korea_sources"]
    assert module.affected_shards(["tests/test_korea_history_witness.py"]) == ["korea_sources"]
    assert module.affected_shards(["src/lawvm/korea/acquisition.py"]) == ["korea_sources"]
    assert module.affected_shards(["src/lawvm/korea/observed_index.py"]) == ["korea_sources"]
    assert module.affected_shards(["src/lawvm/korea/observed_state.py"]) == ["korea_sources"]
    assert module.affected_shards(["src/lawvm/korea/source_benchmark.py"]) == ["korea_sources"]
    assert module.affected_shards(["src/lawvm/korea/replay.py"]) == ["korea_sources"]
    assert module.affected_shards(["scripts/launch_korea_acquisitions.sh"]) == ["korea_sources"]
    assert module.affected_shards(["scripts/launch_korea_observed_index.sh"]) == ["korea_sources"]
    assert module.affected_shards(["scripts/launch_korea_source_bench.sh"]) == ["korea_sources"]
    assert module.affected_shards(["scripts/launch_korea_replay_bench.sh"]) == ["korea_sources"]
    assert module.affected_shards(["scripts/launch_korea_public_acquisitions.sh"]) == ["korea_sources"]
    assert module.affected_shards(["scripts/launch_korea_mirror.sh"]) == ["korea_sources"]


def test_test_shard_evidence_group_expands_to_subshards() -> None:
    module = _load_test_shard_module()

    assert module.expand_shard_names(["evidence"]) == EVIDENCE_EXECUTION_SHARDS
    assert module.affected_shards(["tests/test_evidence.py"]) == ["evidence_claims"]
    assert module.affected_shards(["tests/test_fi_explain_facade.py"]) == ["evidence_reports"]


def test_test_shard_ingest_fast_path_group_is_bounded_and_sufficient() -> None:
    """The ``ingest`` fast-path group (agent convention for ingest-local edits,
    used instead of the ~580-file ``--affected src/lawvm/ingest/...`` closure) is
    pinned to the BOUNDED, SUFFICIENT shard set.

    Coverage-safety of this convenience gate rests on two invariants locked here:

    * it contains every shard that OWNS a test directly exercising ingest
      behaviour (``test_ingest_*`` / ``source_document_*`` -> core_ir_contracts;
      the FI PDF-parse tests -> finland_sources / finland_parse_payload;
      ``fi_calibration`` / ``fi_parse_*`` -> tools_runtime_io), and the
      whole-graph ratchet homes (core_ir_contracts + core_discipline_gates);
    * it stays a STRICT SUBSET of the conservative ``--affected`` closure
      (``finland`` + ``core`` + ``tools_runtime_io``), i.e. it only ever prunes
      the heavy full-corpus replay shards, never adds an unrelated one.

    ``--affected`` itself is intentionally UNCHANGED (a real cross-cutting edit
    must still pull the broad set); this group is the explicit opt-in fast lane.
    """
    module = _load_test_shard_module()

    assert module.expand_shard_names(["ingest"]) == [
        "finland_sources",
        "finland_parse_payload",
        "core_ir_contracts",
        "core_discipline_gates",
        "tools_runtime_io",
    ]

    ingest_shards = set(module.expand_shard_names(["ingest"]))
    assignments = module.shard_assignments()
    file_to_shard = {
        filename: shard
        for shard, filenames in assignments.items()
        for filename in filenames
    }

    # Every direct-behaviour ingest test's owning shard is in the group.
    for behavioural_test in (
        "test_ingest_page_level.py",
        "test_ingest_typography.py",
        "test_ingest_defacsimile.py",
        "test_source_document_coverage.py",
        "test_fi_docling_producer.py",
        "test_fi_nemotron_client.py",
        "test_fi_source_document_pdf.py",
        "test_fi_struct_build_wire.py",
        "test_fi_scan_stratum.py",
        "test_fi_parse_attachments_concurrency.py",
        "test_fi_sdoc_invariants.py",
        "test_fi_calibration.py",
    ):
        owner = file_to_shard[behavioural_test]
        assert owner in ingest_shards, f"{behavioural_test} ({owner}) not in ingest group"

    # Whole-graph ratchets an ingest edit can trip are covered.
    for ratchet_test in (
        "test_module_role_consistency.py",
        "test_naming_hygiene_ratchet.py",
        "test_determinism_firewall.py",
    ):
        assert file_to_shard[ratchet_test] in ingest_shards

    # The fast path only prunes the conservative --affected closure, never widens
    # it: it is a strict subset of what ``src/lawvm/ingest/`` maps to today.
    affected_closure = set(
        module.affected_shards(["src/lawvm/ingest/page_level.py"])
    )
    assert ingest_shards < affected_closure

    # And --affected stays conservative: the ingest-local closure is the whole
    # finland + core groups PLUS tools_runtime_io (the fi_calibration/fi_parse_*
    # ingest drivers that live outside finland/core), strictly larger than the
    # fast path.
    assert affected_closure == set(
        module.expand_shard_names(["finland", "core", "tools_runtime_io"])
    )


def test_test_shard_core_timeline_fast_path_group_is_core_plus_properties() -> None:
    """``core_timeline`` is the inner loop for timeline/output/occurrence
    iteration.  ``--affected src/lawvm/core/`` still maps to ``all``.
    """
    module = _load_test_shard_module()

    assert module.expand_shard_names(["core_timeline"]) == [
        "core_discipline_gates",
        "core_ir_contracts",
        "core_tree_apply",
        "core_compile_projection",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "producer_closed_owners",
        "properties_timeline",
    ]
    assert module.affected_shards(["src/lawvm/core/timeline_results.py"]) == ["all"]
    timeline_shards = set(module.expand_shard_names(["core_timeline"]))
    assert timeline_shards <= set(module.expand_shard_names(["core", "properties_timeline"]))
    assert "uk" not in timeline_shards
    assert "finland_sources" not in timeline_shards


def test_test_shard_group_plan_is_jsonable() -> None:
    module = _load_test_shard_module()

    plan = module.shard_plan("modules")

    assert plan["kind"] == "lawvm_pytest_shard_plan"
    assert plan["selected"] == "modules"
    assert [item["name"] for item in plan["shards"]] == [
        "core_discipline_gates",
        "core_ir_contracts",
        "core_tree_apply",
        "core_compile_projection",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "producer_closed_owners",
        *EVIDENCE_EXECUTION_SHARDS,
        "properties",
        "properties_timeline",
        "substrate",
        "tools_ctsf_gate",
        "tools_cli_debug_hotspot",
        "tools_cli_oracle",
        "tools_cli_debug",
        "tools_runtime_io",
        "tools_audit_restructure",
        "tools_audit_blame",
        "tools_audit_release",
        "tools_bench_inventory",
    ]
    json.dumps(plan)


def test_test_shard_timing_record_is_jsonable() -> None:
    module = _load_test_shard_module()

    record = module.shard_timing_record(
        shard="finland",
        file_count=50,
        elapsed_seconds=123.4567,
        exit_code=0,
    )

    assert record == {
        "kind": "lawvm_pytest_shard_timing",
        "shard": "finland",
        "file_count": 50,
        "elapsed_seconds": 123.457,
        "exit_code": 0,
        "status": "passed",
    }
    json.dumps(record)


def test_work_estimates_are_typed_and_order_longest_first() -> None:
    module = _load_test_shard_module()

    estimates = (
        module.WorkEstimate(
            work_id="short",
            output_ordinal=2,
            wall_seconds_p95=1.0,
            rss_bytes_p95=20,
            required_resources=("archive",),
        ),
        module.WorkEstimate(
            work_id="unknown",
            output_ordinal=3,
            resource_class="source_root",
        ),
        module.WorkEstimate(
            work_id="long",
            output_ordinal=1,
            wall_seconds_p95=10.0,
            rss_bytes_p95=100,
            required_resources=("archive", "source"),
            cache_locality_key="fi:source-1",
        ),
    )

    assert [item.work_id for item in module.order_work_estimates(estimates)] == [
        "long",
        "short",
        "unknown",
    ]
    with pytest.raises(ValueError, match="sorted and unique"):
        module.WorkEstimate(
            work_id="bad",
            output_ordinal=0,
            required_resources=("z", "a"),
        )


def test_memory_derived_worker_cap_is_conservative_and_fail_closed() -> None:
    module = _load_test_shard_module()

    assert module.memory_derived_worker_cap(
        configured_max=8,
        available_cores=12,
        reserve_cores=2,
        memory_budget_bytes=8 * 1024**3,
        measured_p95_worker_rss_bytes=2 * 1024**3,
        conservative_fallback_rss_bytes=3 * 1024**3,
    ) == 4
    assert module.memory_derived_worker_cap(
        configured_max=8,
        available_cores=12,
        reserve_cores=2,
        memory_budget_bytes=8 * 1024**3,
        measured_p95_worker_rss_bytes=None,
        conservative_fallback_rss_bytes=3 * 1024**3,
    ) == 2
    with pytest.raises(ValueError, match="cannot fit one"):
        module.memory_derived_worker_cap(
            configured_max=2,
            available_cores=4,
            reserve_cores=1,
            memory_budget_bytes=1,
            measured_p95_worker_rss_bytes=None,
            conservative_fallback_rss_bytes=2,
        )


def test_work_disposition_wire_roundtrip_and_p95_cap_are_strict() -> None:
    module = _load_test_shard_module()

    dispositions = tuple(
        module.WorkDisposition(
            work_id=f"work-{index}",
            output_ordinal=index,
            status="completed",
            elapsed_seconds=1.0,
            peak_rss_bytes=rss,
        )
        for index, rss in enumerate((100, 200, 300, 400))
    )
    restored = module.WorkDisposition.from_wire(dispositions[0].to_wire())
    assert restored == dispositions[0]
    assert module.p95_peak_rss_bytes(dispositions) == 400
    assert module.memory_derived_worker_cap_from_dispositions(
        configured_max=8,
        available_cores=12,
        reserve_cores=2,
        memory_budget_bytes=2 * 400,
        dispositions=dispositions,
        conservative_fallback_rss_bytes=10_000,
    ) == 2
    assert module.p95_peak_rss_bytes(
        (module.WorkDisposition(
            work_id="missing",
            output_ordinal=0,
            status="completed",
            elapsed_seconds=1.0,
        ),)
    ) is None
    with pytest.raises(ValueError, match="wire fields are not exact"):
        module.WorkDisposition.from_wire(
            {**dispositions[0].to_wire(), "unexpected": True}
        )


def test_timing_history_is_typed_and_fail_closed_on_partial_records(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    timings = tmp_path / "history.jsonl"
    first = module.WorkDisposition(
        work_id="pytest-shard:core",
        output_ordinal=0,
        status="completed",
        elapsed_seconds=2.0,
        peak_rss_bytes=100,
    )
    duplicate = module.WorkDisposition(
        work_id="pytest-shard:core",
        output_ordinal=0,
        status="completed",
        elapsed_seconds=3.0,
        peak_rss_bytes=200,
    )
    for record in (
        module.shard_timing_record(
            shard="core",
            file_count=10,
            elapsed_seconds=2.0,
            exit_code=0,
            run_id="run-a",
            disposition=first,
        ),
        module.shard_timing_record(
            shard="tools",
            file_count=5,
            elapsed_seconds=1.0,
            exit_code=0,
            run_id="run-a",
        ),
        {
            "kind": "lawvm_pytest_shard_timing",
            "shard": "uk",
            "file_count": 1,
            "elapsed_seconds": 1.0,
            "exit_code": 1,
            "run_id": "run-a",
            "work_disposition": {"status": "broken"},
        },
        module.shard_timing_record(
            shard="core",
            file_count=10,
            elapsed_seconds=3.0,
            exit_code=0,
            run_id="run-a",
            disposition=duplicate,
        ),
        module.shard_timing_record(
            shard="other",
            file_count=2,
            elapsed_seconds=4.0,
            exit_code=0,
            run_id="run-b",
            disposition=module.WorkDisposition(
                work_id="pytest-shard:other",
                output_ordinal=0,
                status="completed",
                elapsed_seconds=4.0,
                peak_rss_bytes=400,
            ),
        ),
    ):
        module.append_shard_timing_record(timings, record)

    history = module.load_work_disposition_history(timings, run_id="run-a")
    assert history.source == str(timings)
    assert history.run_id == "run-a"
    assert history.dispositions == (first,)
    assert history.complete is False
    assert [item.record_index for item in history.rejections] == [1, 2, 3]
    assert "no typed work_disposition" in history.rejections[0].reason
    assert history.rejections[1].reason.startswith("work_disposition:ValueError:")
    assert "duplicate work disposition attempt" in history.rejections[2].reason
    with pytest.raises(ValueError, match="history is incomplete"):
        module.memory_derived_worker_cap_from_history(
            configured_max=4,
            available_cores=8,
            reserve_cores=1,
            memory_budget_bytes=8_000,
            history=history,
            conservative_fallback_rss_bytes=10_000,
        )

    complete = module.WorkDispositionHistory(
        source="synthetic",
        run_id="run-a",
        dispositions=(first,),
    )
    assert module.memory_derived_worker_cap_from_history(
        configured_max=4,
        available_cores=8,
        reserve_cores=1,
        memory_budget_bytes=200,
        history=complete,
        conservative_fallback_rss_bytes=10_000,
    ) == 2


def test_peak_rss_observer_is_root_free_and_typed() -> None:
    module = _load_test_shard_module()

    observed = module._process_tree_rss_bytes(os.getpid())
    if observed is None:
        pytest.skip("procfs RSS is unavailable in this environment")
    assert observed > 0

    sampler = module._start_peak_rss_sampler(os.getpid())
    time.sleep(0.06)
    peak = module._finish_peak_rss_sampler(sampler)
    assert peak is not None
    assert peak >= observed

    disposition = module.disposition_for_exit_code(
        work_id="pytest-shard:test",
        output_ordinal=0,
        elapsed_seconds=1.0,
        exit_code=0,
        peak_rss_bytes=peak,
    )
    assert disposition.peak_rss_bytes == peak
    assert disposition.to_wire()["peak_rss_bytes"] == peak


def test_peak_rss_sampler_observes_allocating_child() -> None:
    module = _load_test_shard_module()
    allocation = 48 * 1024**2
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import time; "
                f"value = bytearray({allocation}); "
                "value[::4096] = b'x' * (len(value) // 4096); "
                "time.sleep(0.4)"
            ),
        ]
    )
    sampler = module._start_peak_rss_sampler(child.pid)
    try:
        assert child.wait(timeout=5) == 0
    finally:
        peak = module._finish_peak_rss_sampler(sampler)
    assert peak is not None
    assert peak > allocation // 2


def test_parallel_result_exposes_complete_oom_disposition() -> None:
    module = _load_test_shard_module()

    result = module.ParallelShardResult(
        shard="finland_replay_compile",
        file_count=12,
        elapsed_seconds=3.5,
        exit_code=137,
        output="",
        output_ordinal=4,
        peak_rss_bytes=7 * 1024**2,
    )
    disposition = result.disposition
    assert disposition.work_id == "pytest-shard:finland_replay_compile"
    assert disposition.output_ordinal == 4
    assert disposition.status == "oom"
    assert disposition.diagnostic == "child exited 137 (likely cgroup OOM)"
    assert disposition.exit_code == 137
    assert disposition.peak_rss_bytes == 7 * 1024**2
    record = module.shard_timing_record(
        shard=result.shard,
        file_count=result.file_count,
        elapsed_seconds=result.elapsed_seconds,
        exit_code=result.exit_code,
        disposition=disposition,
    )
    assert record["work_disposition"] == disposition.to_wire()


def test_test_shard_uses_explicit_worker_budget_for_heavy_finland_source_shard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.delenv("LAWVM_PYTEST_WORKERS", raising=False)
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "32G")
    assert module._pytest_workers_for_shard("finland_sources") == "8"
    assert module._pytest_workers_for_shard("tools_cli_debug") == "8"
    assert module._pytest_workers_for_shard("finland_replay_rules") == "4"


def test_test_shard_global_worker_override_wins_over_shard_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.setenv("LAWVM_PYTEST_WORKERS", "0")
    assert module._pytest_workers_for_shard("finland_sources") == "0"


@pytest.mark.parametrize(("budget", "workers"), [("5G", "0"), ("8G", "4")])
def test_core_ir_worker_default_respects_aggregate_budget(
    budget: str, workers: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load_test_shard_module()
    monkeypatch.setenv("LAWVM_CI_MEMCAP", budget)
    assert module._pytest_workers_for_shard("core_ir_contracts") == workers
    assert module.pytest_workers_for_batch_member(
        "core_ir_contracts", batch_size=4, available_cores=16
    ) == workers

    monkeypatch.setenv("LAWVM_PYTEST_WORKERS", "2")
    assert module._pytest_workers_for_shard("core_ir_contracts") == "2"
    assert module.pytest_workers_for_batch_member(
        "core_ir_contracts", batch_size=4, available_cores=16
    ) == "2"


def test_test_shard_assertion_mode_is_opt_in_and_explicit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.delenv("LAWVM_PYTEST_ASSERT_MODE", raising=False)
    assert module._pytest_assert_args() == []

    monkeypatch.setenv("LAWVM_PYTEST_ASSERT_MODE", "plain")
    assert module._pytest_assert_args() == ["--assert=plain"]

    monkeypatch.setenv("LAWVM_PYTEST_ASSERT_MODE", "invalid")
    with pytest.raises(ValueError, match="LAWVM_PYTEST_ASSERT_MODE"):
        module._pytest_assert_args()


def test_test_shard_caps_native_math_threads_without_touching_process_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.setenv("LAWVM_NATIVE_THREADS", "1")
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "32")
    env = module._native_thread_env({"LAWVM_NATIVE_THREADS": "1", "OPENBLAS_NUM_THREADS": "32"})
    assert env["OPENBLAS_NUM_THREADS"] == "1"
    assert env["OMP_NUM_THREADS"] == "1"
    assert env["OMP_THREAD_LIMIT"] == "1"
    assert env["MKL_NUM_THREADS"] == "1"
    assert env["BLIS_NUM_THREADS"] == "1"
    assert env["NUMEXPR_NUM_THREADS"] == "1"
    assert env["LAWVM_NATIVE_THREADS"] == "1"

    wider = module._native_thread_env({"LAWVM_NATIVE_THREADS": "3"})
    assert {wider[name] for name in module._NATIVE_THREAD_ENV_VARS} == {"3"}

    with pytest.raises(ValueError, match="positive integer"):
        module._native_thread_env({"LAWVM_NATIVE_THREADS": "0"})


def test_test_shard_memcap_fails_closed_when_systemd_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.setenv("LAWVM_CI_MEMCAP", "1G")
    monkeypatch.delenv("LAWVM_CI_SYSTEMD_SCOPE", raising=False)
    monkeypatch.setattr(module.shutil, "which", lambda _name: None)

    with pytest.raises(RuntimeError, match="refusing uncapped shard execution"):
        module._memcap_wrap_cmd(["true"])


def test_test_shard_memcap_respects_outer_aggregate_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.setenv("LAWVM_CI_MEMCAP", "32G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "32G")

    command = ["uv", "run", "python", "-m", "pytest"]
    assert module._memcap_wrap_cmd(command) is command


def test_test_shard_memcap_rejects_over_aggregate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.setenv("LAWVM_CI_MEMCAP", "33G")

    with pytest.raises(RuntimeError, match="LAWVM_CI_RESOURCE_CAP_INVALID"):
        module._memcap_wrap_cmd(["true"])


def test_test_shard_memcap_defaults_uncapped_direct_run_to_eight_gib(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.delenv("LAWVM_CI_MEMCAP", raising=False)
    monkeypatch.delenv("LAWVM_CI_SYSTEMD_SCOPE", raising=False)
    monkeypatch.setattr(module.shutil, "which", lambda _name: "/usr/bin/systemd-run")
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stderr=b""),
    )

    wrapped = module._memcap_wrap_cmd(["true"])
    assert "MemoryMax=8G" in wrapped


def test_test_shard_memcap_wraps_a_direct_shard_with_systemd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()

    monkeypatch.setenv("LAWVM_CI_MEMCAP", "8G")
    monkeypatch.delenv("LAWVM_CI_SYSTEMD_SCOPE", raising=False)
    monkeypatch.setattr(module.shutil, "which", lambda _name: "/usr/bin/systemd-run")
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stderr=b""),
    )

    wrapped = module._memcap_wrap_cmd(["true"])
    assert wrapped[:4] == ["systemd-run", "--user", "--scope", "-q"]
    assert "MemoryMax=8G" in wrapped
    assert "MemorySwapMax=2G" in wrapped
    assert wrapped[-1] == "true"


@pytest.mark.parametrize("option", ("--help", "-h"))
def test_canonical_ci_prints_help_with_default_aggregate_budget(
    option: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[1]
    monkeypatch.delenv("LAWVM_CI_AGGREGATE_MEMCAP", raising=False)
    monkeypatch.delenv("LAWVM_CI_MEMCAP", raising=False)
    result = subprocess.run(
        ["bash", str(root / "scripts/ci.sh"), option],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "./scripts/ci_sharded.sh --affected" in result.stdout


def test_canonical_ci_declares_one_thirty_two_gib_aggregate_scope() -> None:
    script = (Path(__file__).resolve().parents[1] / "scripts/ci.sh").read_text(
        encoding="utf-8"
    )

    assert 'CI_MEMCAP="${LAWVM_CI_AGGREGATE_MEMCAP:-${LAWVM_CI_MEMCAP:-32G}}"' in script
    assert "aggregate cap must be 1G..32G" in script
    assert 'memory_high="28G"' in script
    assert '--property="MemoryMax=${CI_MEMCAP}"' in script
    assert '--property="MemoryHigh=${memory_high}"' in script
    assert '--property="MemorySwapMax=2G"' in script
    assert '--property="TasksMax=1024"' in script
    assert '"PATH=$ci_path"' in script
    assert 'env "${forwarded_env[@]}"' in script
    assert "refusing uncapped execution" in script


def test_ci_entrypoints_export_native_thread_budget() -> None:
    root = Path(__file__).resolve().parents[1]
    for relative in ("scripts/ci_sharded.sh", "scripts/release_hygiene.sh"):
        script = (root / relative).read_text(encoding="utf-8")
        assert 'LAWVM_NATIVE_THREADS="${LAWVM_NATIVE_THREADS:-1}"' in script
        assert 'export OPENBLAS_NUM_THREADS="$LAWVM_NATIVE_THREADS"' in script
        assert 'export OMP_THREAD_LIMIT="$LAWVM_NATIVE_THREADS"' in script


def test_test_shard_timing_record_can_include_run_id() -> None:
    module = _load_test_shard_module()

    record = module.shard_timing_record(
        shard="uk",
        file_count=13,
        elapsed_seconds=2.5,
        exit_code=0,
        run_id="local-full-1",
    )

    assert record["run_id"] == "local-full-1"
    json.dumps(record)


def test_test_shard_appends_timing_jsonl(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    out = tmp_path / "nested" / "timings.jsonl"
    record = module.shard_timing_record(
        shard="tools",
        file_count=42,
        elapsed_seconds=1.0,
        exit_code=1,
    )

    module.append_shard_timing_record(out, record)

    assert json.loads(out.read_text(encoding="utf-8")) == {
        "kind": "lawvm_pytest_shard_timing",
        "shard": "tools",
        "file_count": 42,
        "elapsed_seconds": 1.0,
        "exit_code": 1,
        "status": "failed",
    }


def test_test_shard_timing_balance_report_uses_latest_shard_records(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    timings = tmp_path / "timings.jsonl"
    for record in [
        module.shard_timing_record(shard="core", file_count=10, elapsed_seconds=20.0, exit_code=0),
        module.shard_timing_record(shard="tools", file_count=5, elapsed_seconds=5.0, exit_code=0),
        module.shard_timing_record(shard="core", file_count=11, elapsed_seconds=33.0, exit_code=0),
    ]:
        module.append_shard_timing_record(timings, record)

    report = module.shard_timing_balance_report(timings, imbalance_threshold=1.5)

    assert report["kind"] == "lawvm_pytest_shard_balance_report"
    assert report["run_id_filter"] is None
    assert report["record_count"] == 3
    assert report["valid_record_count"] == 3
    assert report["latest_shard_count"] == 2
    assert report["latest_run_ids"] == []
    assert report["total_elapsed_seconds"] == 38.0
    assert report["average_elapsed_seconds"] == 19.0
    assert report["imbalance_ratio"] == 6.6
    assert report["overweight_shards"] == ["core"]
    assert report["single_file_hotspots"] == []
    assert report["single_file_hotspot_profiles"] == []
    assert report["splittable_hotspots"] == ["core"]
    assert report["shards"] == [
        {
            "shard": "core",
            "elapsed_seconds": 33.0,
            "file_count": 11,
            "seconds_per_file": 3.0,
            "status": "passed",
        },
        {
            "shard": "tools",
            "elapsed_seconds": 5.0,
            "file_count": 5,
            "seconds_per_file": 1.0,
            "status": "passed",
        },
    ]
    assert report["invalid_records"] == []
    json.dumps(report)


def test_test_shard_timing_balance_report_records_invalid_jsonl(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    timings = tmp_path / "timings.jsonl"
    timings.write_text(
        "\n".join([
            json.dumps(module.shard_timing_record(shard="tools", file_count=5, elapsed_seconds=5.0, exit_code=0)),
            "not-json",
            json.dumps({"kind": "lawvm_pytest_shard_timing", "shard": "core"}),
            json.dumps({
                "kind": "lawvm_pytest_shard_timing",
                "shard": "uk",
                "file_count": 13,
                "elapsed_seconds": 2.0,
                "run_id": 123,
            }),
        ]),
        encoding="utf-8",
    )

    report = module.shard_timing_balance_report(timings)

    assert report["valid_record_count"] == 1
    assert report["invalid_record_count"] == 3
    assert [item["kind"] for item in report["invalid_records"]] == [
        "lawvm_pytest_shard_timing_invalid",
        "lawvm_pytest_shard_timing_invalid",
        "lawvm_pytest_shard_timing_invalid",
    ]


def test_test_shard_timing_balance_report_filters_by_run_id(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    timings = tmp_path / "timings.jsonl"
    for record in [
        module.shard_timing_record(
            shard="uk",
            file_count=13,
            elapsed_seconds=2.0,
            exit_code=0,
            run_id="full-a",
        ),
        module.shard_timing_record(
            shard="boundary",
            file_count=1,
            elapsed_seconds=1.0,
            exit_code=0,
            run_id="full-a",
        ),
        module.shard_timing_record(
            shard="uk",
            file_count=13,
            elapsed_seconds=99.0,
            exit_code=0,
            run_id="narrow-b",
        ),
    ]:
        module.append_shard_timing_record(timings, record)

    report = module.shard_timing_balance_report(timings, run_id="full-a")

    assert report["run_id_filter"] == "full-a"
    assert report["record_count"] == 3
    assert report["valid_record_count"] == 2
    assert report["latest_run_ids"] == ["full-a"]
    assert report["total_elapsed_seconds"] == 3.0
    assert [row["shard"] for row in report["shards"]] == ["uk", "boundary"]


def test_test_shard_timing_balance_report_identifies_single_file_hotspots(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    timings = tmp_path / "timings.jsonl"
    for record in [
        module.shard_timing_record(shard="single_hotspot", file_count=1, elapsed_seconds=30.0, exit_code=0),
        module.shard_timing_record(shard="multi_hotspot", file_count=5, elapsed_seconds=25.0, exit_code=0),
        module.shard_timing_record(shard="small", file_count=4, elapsed_seconds=1.0, exit_code=0),
    ]:
        module.append_shard_timing_record(timings, record)

    report = module.shard_timing_balance_report(timings, imbalance_threshold=1.2)

    assert report["overweight_shards"] == ["single_hotspot", "multi_hotspot"]
    assert report["single_file_hotspots"] == ["single_hotspot"]
    assert report["single_file_hotspot_profiles"] == [
        {
            "shard": "single_hotspot",
            "file": None,
            "command": (
                "LAWVM_PYTEST_WORKERS=0 ./scripts/test_shard.sh run "
                "single_hotspot -- --durations=25"
            ),
        }
    ]
    assert report["splittable_hotspots"] == ["multi_hotspot"]


def test_test_shard_timing_balance_report_profiles_known_single_file_hotspot(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    timings = tmp_path / "timings.jsonl"
    for record in [
        module.shard_timing_record(
            shard="tools_cli_debug_hotspot",
            file_count=1,
            elapsed_seconds=30.0,
            exit_code=0,
        ),
        module.shard_timing_record(
            shard="tools_cli_debug",
            file_count=8,
            elapsed_seconds=1.0,
            exit_code=0,
        ),
    ]:
        module.append_shard_timing_record(timings, record)

    report = module.shard_timing_balance_report(timings, imbalance_threshold=1.2)

    assert report["single_file_hotspot_profiles"] == [
        {
            "shard": "tools_cli_debug_hotspot",
            "file": "tests/test_fi_cli_debug_tools.py",
            "command": (
                "LAWVM_PYTEST_WORKERS=0 ./scripts/test_shard.sh run "
                "tools_cli_debug_hotspot -- --durations=25"
            ),
        }
    ]


def test_test_shard_timings_cli_outputs_json(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "test_shard.py"
    timings = tmp_path / "timings.jsonl"
    timings.write_text(
        json.dumps({
            "kind": "lawvm_pytest_shard_timing",
            "shard": "tools",
            "file_count": 5,
            "elapsed_seconds": 5.0,
            "exit_code": 0,
            "status": "passed",
            "run_id": "run-1",
        })
        + "\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [str(script), "timings", str(timings), "--json", "--run-id", "run-1"],
        check=False,
        cwd=root,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["kind"] == "lawvm_pytest_shard_balance_report"
    assert payload["run_id_filter"] == "run-1"
    assert payload["latest_run_ids"] == ["run-1"]
    assert payload["shards"][0]["shard"] == "tools"


def test_parallel_shard_batches_expand_deterministically_without_duplicates() -> None:
    module = _load_test_shard_module()

    assert module.parallel_shard_batches(
        ["norway", "sweden_fetch", "eu"],
        max_parallel=1,
    ) == (("norway",), ("sweden_fetch",), ("eu",))
    assert module.parallel_shard_batches(
        ["new_zealand"],
        max_parallel=1,
    ) == (
        ("new_zealand_sources",),
        ("new_zealand_effects",),
        ("new_zealand_reports",),
    )
    with pytest.raises(ValueError, match="duplicates"):
        module.parallel_shard_batches(["norway", "norway"], max_parallel=2)


def _write_shard_history(
    module: Any,
    path: Path,
    rows: list[tuple[str, float, int]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for shard, elapsed, rss in rows:
            disposition = module.disposition_for_exit_code(
                work_id=f"pytest-shard:{shard}",
                output_ordinal=0,
                elapsed_seconds=elapsed,
                exit_code=0,
                peak_rss_bytes=rss,
            )
            record = module.shard_timing_record(
                shard=shard,
                file_count=1,
                elapsed_seconds=elapsed,
                exit_code=0,
                disposition=disposition,
            )
            handle.write(json.dumps(record) + "\n")


def test_order_shards_for_execution_puts_fail_fast_ratchets_first() -> None:
    module = _load_test_shard_module()

    assert module.order_shards_for_execution(
        ["uk", "core_ir_contracts", "estonia_sources", "core_discipline_gates"]
    ) == [
        "core_discipline_gates",
        "core_ir_contracts",
        "uk",
        "estonia_sources",
    ]
    assert module.FAIL_FAST_AST_RATCHET_FILES == (
        "tests/test_quoted_annotation_policy_ratchet.py",
        "tests/test_core_typing_budget_ratchet.py",
        "tests/test_core_dict_get_guess_ratchet.py",
    )
    assert module.FAIL_FAST_INVENTORY_RATCHET_FILES == (
        "tests/test_naming_hygiene_ratchet.py",
        "tests/test_module_role_consistency.py",
    )
    assert module.FAIL_FAST_RATCHET_FILES == (
        *module.FAIL_FAST_AST_RATCHET_FILES,
        *module.FAIL_FAST_INVENTORY_RATCHET_FILES,
    )
    for relative in module.FAIL_FAST_RATCHET_FILES:
        assert (Path(__file__).resolve().parents[1] / relative).is_file()


def test_parallel_shard_batches_serial_puts_fail_fast_shards_first() -> None:
    module = _load_test_shard_module()

    assert module.parallel_shard_batches(
        ["uk", "core_discipline_gates", "eu"],
        max_parallel=1,
    ) == (("core_discipline_gates",), ("uk",), ("eu",))


def test_parallel_shard_batches_overlap_longest_with_fail_fast_when_rss_fits(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    gib = 1024**3
    _write_shard_history(
        module,
        history,
        [
            ("uk", 200.0, 6 * gib),
            ("core_discipline_gates", 50.0, 2 * gib),
            ("core_ir_contracts", 40.0, 2 * gib),
        ],
    )

    batches = module.parallel_shard_batches(
        ["uk", "core_discipline_gates", "core_ir_contracts"],
        max_parallel=2,
        history_path=history,
        memory_cap_bytes=16 * gib,
    )

    assert batches == (
        ("core_discipline_gates", "uk"),
        ("core_ir_contracts",),
    )


def test_parallel_shard_batches_packs_more_than_two_when_budget_allows(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    gib = 1024**3
    _write_shard_history(
        module,
        history,
        [
            ("norway", 100.0, 3 * gib),
            ("sweden_fetch", 90.0, 3 * gib),
            ("sweden_misc", 20.0, 2 * gib),
            ("eu", 10.0, 2 * gib),
        ],
    )

    batches = module.parallel_shard_batches(
        ["norway", "sweden_fetch", "sweden_misc", "eu"],
        max_parallel=4,
        history_path=history,
        memory_cap_bytes=16 * gib,
    )

    assert batches == (("norway", "sweden_fetch", "sweden_misc", "eu"),)


def test_parallel_shard_batches_overlap_longest_shards_in_one_wave(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    gib = 1024**3
    _write_shard_history(
        module,
        history,
        [
            ("norway", 100.0, 6 * gib),
            ("sweden_fetch", 90.0, 5 * gib),
            ("sweden_misc", 20.0, 4 * gib),
            ("eu", 10.0, 2 * gib),
        ],
    )

    batches = module.parallel_shard_batches(
        ["norway", "sweden_fetch", "sweden_misc", "eu"],
        max_parallel=2,
        history_path=history,
        memory_cap_bytes=16 * gib,
    )

    assert batches == (("norway", "sweden_fetch"), ("sweden_misc", "eu"))


def test_parallel_shard_batches_overlap_four_heavies_under_sixteen_gib(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    gib = 1024**3
    _write_shard_history(
        module,
        history,
        [
            ("tools_ctsf_gate", 1528.0, int(4.64 * gib)),
            ("finland_sources", 1222.0, int(4.14 * gib)),
            ("finland_replay_products_core", 1044.0, int(2.14 * gib)),
            ("core_discipline_gates", 709.0, int(2.01 * gib)),
        ],
    )

    batches = module.parallel_shard_batches(
        [
            "tools_ctsf_gate",
            "finland_sources",
            "finland_replay_products_core",
            "core_discipline_gates",
        ],
        max_parallel=4,
        history_path=history,
        memory_cap_bytes=16 * gib,
    )

    assert batches == (
        (
            "core_discipline_gates",
            "tools_ctsf_gate",
            "finland_sources",
            "finland_replay_products_core",
        ),
    )


def test_parallel_shard_batches_enforces_aggregate_headroom(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    gib = 1024**3
    _write_shard_history(
        module,
        history,
        [("norway", 10.0, 8 * gib), ("sweden_fetch", 5.0, 8 * gib)],
    )

    assert module.parallel_shard_batches(
        ["norway", "sweden_fetch"],
        max_parallel=2,
        history_path=history,
        memory_cap_bytes=16 * gib,
    ) == (("norway",), ("sweden_fetch",))


def test_parallel_shard_batches_uses_conservative_rss_when_history_missing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    _write_shard_history(module, history, [("norway", 10.0, 100)])

    assert module.parallel_shard_batches(
        ["norway", "sweden_fetch"],
        max_parallel=2,
        history_path=history,
        memory_cap_bytes=16 * 1024**3,
    ) == (("norway", "sweden_fetch"),)
    captured = capsys.readouterr().err
    assert "LAWVM_CI_PARALLEL_SHARDS_MISSING_RSS" in captured
    assert "sweden_fetch" in captured


def test_parallel_shard_batches_missing_rss_still_respects_budget(
    tmp_path: Path,
) -> None:
    module = _load_test_shard_module()
    history = tmp_path / "history.jsonl"
    history.write_text("", encoding="utf-8")
    gib = 1024**3

    assert module.parallel_shard_batches(
        ["sweden_fetch", "eu"],
        max_parallel=2,
        history_path=history,
        memory_cap_bytes=16 * gib,
    ) == (("sweden_fetch",), ("eu",))
    assert module.MISSING_SHARD_RSS_BYTES == 8 * gib


def test_pack_rss_bytes_uses_measured_or_conservative_default() -> None:
    module = _load_test_shard_module()
    measured = module.ShardHistoryEstimate(
        shard="uk",
        elapsed_seconds_p95=1.0,
        peak_rss_bytes_p95=100,
    )
    missing = module.ShardHistoryEstimate(
        shard="eu",
        elapsed_seconds_p95=None,
        peak_rss_bytes_p95=None,
    )
    assert module.pack_rss_bytes(measured) == 100
    assert module.pack_rss_bytes(missing) == module.MISSING_SHARD_RSS_BYTES


def test_parallel_shard_batch_runs_children_and_merges_timing_in_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()
    commands: list[list[str]] = []

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            # The production sampler observes Popen.pid; use the test process
            # as a stable procfs witness for this in-memory child double.
            self.pid = os.getpid()
            self.returncode = 0

        def communicate(self) -> tuple[str, None]:
            time.sleep(0.08 if self.command[-1] == "norway" else 0.01)
            return (f"output:{self.command[-1]}\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    def _fake_popen(command: list[str], **_: object) -> _FakeProcess:
        commands.append(command)
        return _FakeProcess(command)

    monkeypatch.setattr(module.subprocess, "Popen", _fake_popen)
    # Own the fit inputs. An ambient LAWVM_PYTEST_WORKERS bypasses the
    # per-batch cap and can refuse the second child after the first starts.
    monkeypatch.delenv("LAWVM_PYTEST_WORKERS", raising=False)
    monkeypatch.setenv("LAWVM_CI_AVAILABLE_CORES", "4")
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "2G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "2G")
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(
        module,
        history_path,
        [("norway", 10.0, 100), ("sweden_fetch", 1.0, 100)],
    )
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))
    timing_path = tmp_path / "parallel-timings.jsonl"
    assert (
        module.run_shard_batch(
            ["sweden_fetch", "norway"],
            max_parallel=2,
            timing_jsonl=str(timing_path),
        )
        == 0
    )
    assert [command[-1] for command in commands] == ["norway", "sweden_fetch"]
    records = [
        json.loads(line)
        for line in timing_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [record["shard"] for record in records] == ["sweden_fetch", "norway"]
    assert all(record["status"] == "passed" for record in records)
    elapsed_by_shard = {record["shard"]: record["elapsed_seconds"] for record in records}
    assert elapsed_by_shard["norway"] > elapsed_by_shard["sweden_fetch"]


def test_batch_pytest_worker_cap_divides_cores_by_batch_size() -> None:
    module = _load_test_shard_module()

    assert module.batch_pytest_worker_cap(batch_size=4, available_cores=16) == 4
    assert module.batch_pytest_worker_cap(batch_size=1, available_cores=16) == 16
    assert module.batch_pytest_worker_cap(batch_size=8, available_cores=16) == 2
    assert module.batch_pytest_worker_cap(batch_size=20, available_cores=16) == 1
    with pytest.raises(ValueError, match="batch_size"):
        module.batch_pytest_worker_cap(batch_size=0, available_cores=16)


def test_pytest_workers_for_batch_member_caps_shard_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()
    monkeypatch.delenv("LAWVM_PYTEST_WORKERS", raising=False)
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "32G")

    assert (
        module.pytest_workers_for_batch_member(
            "finland_sources",
            batch_size=4,
            available_cores=16,
        )
        == "4"
    )
    assert (
        module.pytest_workers_for_batch_member(
            "uk",
            batch_size=4,
            available_cores=16,
        )
        == "4"
    )
    assert (
        module.pytest_workers_for_batch_member(
            "finland_sources",
            batch_size=1,
            available_cores=16,
        )
        == "8"
    )
    monkeypatch.setenv("LAWVM_PYTEST_WORKERS", "3")
    assert (
        module.pytest_workers_for_batch_member(
            "finland_sources",
            batch_size=4,
            available_cores=16,
        )
        == "3"
    )


def test_parallel_shard_batch_sets_per_child_worker_cap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()
    worker_env: dict[str, str] = {}

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 0

        def communicate(self) -> tuple[str, None]:
            return (f"output:{self.command[-1]}\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    def _fake_popen(command: list[str], **kwargs: object) -> _FakeProcess:
        raw_env = kwargs.get("env")
        assert isinstance(raw_env, dict)
        typed_env = cast(dict[str, str], raw_env)
        worker_env[command[-1]] = typed_env["LAWVM_PYTEST_WORKERS"]
        return _FakeProcess(command)

    monkeypatch.setattr(module.subprocess, "Popen", _fake_popen)
    monkeypatch.delenv("LAWVM_PYTEST_WORKERS", raising=False)
    monkeypatch.setenv("LAWVM_CI_AVAILABLE_CORES", "16")
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    history_path = tmp_path / "history.jsonl"
    gib = 1024**3
    _write_shard_history(
        module,
        history_path,
        [
            ("norway", 10.0, gib),
            ("eu", 10.0, gib),
            ("sweden_fetch", 10.0, gib),
            ("sweden_misc", 10.0, gib),
        ],
    )
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))
    assert (
        module.run_shard_batch(
            ["norway", "eu", "sweden_fetch", "sweden_misc"],
            max_parallel=4,
        )
        == 0
    )
    assert worker_env == {
        "norway": "4",
        "eu": "4",
        "sweden_fetch": "4",
        "sweden_misc": "4",
    }


def test_parallel_shard_batch_announces_failure_before_sibling_finishes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_test_shard_module()
    failed_announced = threading.Event()
    long_finished = threading.Event()
    seen_during_long = {"value": False}
    real_print = builtins.print

    def _print(*args: object, **kwargs: Any) -> None:
        text = " ".join(str(arg) for arg in args)
        if "FAILED" in text:
            failed_announced.set()
        real_print(*args, **kwargs)

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 1 if command[-1] == "sweden_fetch" else 0

        def communicate(self) -> tuple[str, None]:
            shard = self.command[-1]
            if shard == "sweden_fetch":
                time.sleep(0.02)
                return ("fail-output:sweden_fetch\n", None)
            seen = failed_announced.wait(timeout=2.0)
            seen_during_long["value"] = seen
            long_finished.set()
            if not seen:
                return ("long-sibling-missed-failure\n", None)
            return ("output:norway\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    def _fake_popen(command: list[str], **_: object) -> _FakeProcess:
        return _FakeProcess(command)

    monkeypatch.setattr(builtins, "print", _print)
    monkeypatch.setattr(module.subprocess, "Popen", _fake_popen)
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    run_id = f"ci-batch-fail-{tmp_path.name}"
    monkeypatch.setenv("LAWVM_CI_TIMING_RUN_ID", run_id)
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(
        module,
        history_path,
        [("norway", 10.0, 100), ("sweden_fetch", 1.0, 100)],
    )
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))

    exit_code = module.run_shard_batch(
        ["sweden_fetch", "norway"],
        max_parallel=2,
    )

    captured = capsys.readouterr().out
    log_path = (
        Path(__file__).resolve().parents[1]
        / ".tmp"
        / "ci-shard-logs"
        / run_id
        / "sweden_fetch.log"
    )
    assert exit_code != 0
    assert failed_announced.is_set()
    assert long_finished.is_set()
    assert seen_during_long["value"] is True
    assert "FAILED" in captured
    assert str(log_path) in captured or str(log_path.relative_to(Path(__file__).resolve().parents[1])) in captured
    assert log_path.is_file()
    assert "fail-output:sweden_fetch" in log_path.read_text(encoding="utf-8")
    fail_at = captured.find("FAILED")
    norway_summary_at = captured.find("=== parallel shard norway")
    assert fail_at != -1
    assert norway_summary_at == -1 or fail_at < norway_summary_at


def test_parallel_shard_batch_refills_a_slot_before_the_wave_finishes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()
    commands: list[str] = []
    popen_times: dict[str, float] = {}
    communicate_done: dict[str, float] = {}
    communicate_started = threading.Barrier(2, timeout=2.0)
    eu_started = threading.Event()

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 0

        def communicate(self) -> tuple[str, None]:
            shard = self.command[-1]
            if shard in {"norway", "sweden_fetch"}:
                communicate_started.wait()
            if shard == "norway":
                # Slow remaining slot: refill must start ``eu`` before this
                # returns. An Event, not a sleep, so constrained cores cannot
                # reorder the assertion.
                assert eu_started.wait(timeout=2.0)
            communicate_done[shard] = time.perf_counter()
            return (f"output:{shard}\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    def _fake_popen(command: list[str], **_: object) -> _FakeProcess:
        shard = command[-1]
        commands.append(shard)
        popen_times[shard] = time.perf_counter()
        if shard == "eu":
            eu_started.set()
        return _FakeProcess(command)

    monkeypatch.setattr(module.subprocess, "Popen", _fake_popen)
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    monkeypatch.setenv("LAWVM_CI_AVAILABLE_CORES", "16")
    run_id = f"ci-batch-refill-{tmp_path.name}"
    monkeypatch.setenv("LAWVM_CI_TIMING_RUN_ID", run_id)
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(
        module,
        history_path,
        [
            ("norway", 20.0, 100),
            ("sweden_fetch", 10.0, 100),
            ("eu", 1.0, 100),
        ],
    )
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))
    timing_path = tmp_path / "parallel-timings.jsonl"

    assert (
        module.run_shard_batch(
            ["eu", "sweden_fetch", "norway"],
            max_parallel=2,
            timing_jsonl=str(timing_path),
        )
        == 0
    )
    assert commands[:2] == ["norway", "sweden_fetch"]
    assert commands[2] == "eu"
    assert popen_times["eu"] >= communicate_done["sweden_fetch"]
    assert popen_times["eu"] < communicate_done["norway"]
    records = [
        json.loads(line)
        for line in timing_path.read_text(encoding="utf-8").splitlines()
    ]
    # Completion-log order of ``eu`` vs ``norway`` is not the refill
    # property; both finish after ``eu`` is started.
    assert records[0]["shard"] == "sweden_fetch"
    assert {record["shard"] for record in records} == {"norway", "sweden_fetch", "eu"}
    assert all(record["status"] == "passed" for record in records)


def test_parallel_shard_batch_success_records_every_shard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_test_shard_module()
    commands: list[str] = []

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 0

        def communicate(self) -> tuple[str, None]:
            return (f"output:{self.command[-1]}\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    def _fake_popen(command: list[str], **_: object) -> _FakeProcess:
        commands.append(command[-1])
        return _FakeProcess(command)

    monkeypatch.setattr(module.subprocess, "Popen", _fake_popen)
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    run_id = f"ci-batch-success-{tmp_path.name}"
    monkeypatch.setenv("LAWVM_CI_TIMING_RUN_ID", run_id)
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(
        module,
        history_path,
        [
            ("norway", 3.0, 100),
            ("sweden_fetch", 2.0, 100),
            ("eu", 1.0, 100),
        ],
    )
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))
    timing_path = tmp_path / "parallel-timings.jsonl"

    assert (
        module.run_shard_batch(
            ["sweden_fetch", "eu", "norway"],
            max_parallel=2,
            timing_jsonl=str(timing_path),
        )
        == 0
    )
    assert set(commands) == {"norway", "sweden_fetch", "eu"}
    records = [
        json.loads(line)
        for line in timing_path.read_text(encoding="utf-8").splitlines()
    ]
    assert {record["shard"] for record in records} == {"norway", "sweden_fetch", "eu"}
    assert all(record["status"] == "passed" for record in records)
    root = Path(__file__).resolve().parents[1]
    for shard in ("norway", "sweden_fetch", "eu"):
        log_path = root / ".tmp" / "ci-shard-logs" / run_id / f"{shard}.log"
        assert log_path.is_file()
        assert f"output:{shard}" in log_path.read_text(encoding="utf-8")


def test_parallel_shard_batch_keeps_going_after_a_shard_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_test_shard_module()
    commands: list[str] = []

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 1 if command[-1] == "sweden_fetch" else 0

        def communicate(self) -> tuple[str, None]:
            shard = self.command[-1]
            if shard == "sweden_fetch":
                return (
                    "FAILED tests/test_keep.py::test_banked - AssertionError: banked red\n"
                    "=== 1 failed, 4 passed, 0 errors in 0.20s ===\n",
                    None,
                )
            return (
                f"=== 3 passed in 0.10s ===\noutput:{shard}\n",
                None,
            )

        def terminate(self) -> None:
            self.returncode = 143

    def _fake_popen(command: list[str], **_: object) -> _FakeProcess:
        commands.append(command[-1])
        return _FakeProcess(command)

    monkeypatch.setattr(module.subprocess, "Popen", _fake_popen)
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    monkeypatch.setenv("LAWVM_CI_BASELINE_REDS", "0")
    run_id = f"ci-batch-keep-{tmp_path.name}"
    monkeypatch.setenv("LAWVM_CI_TIMING_RUN_ID", run_id)
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(
        module,
        history_path,
        [
            ("norway", 40.0, 100),
            ("sweden_fetch", 30.0, 100),
            ("eu", 20.0, 100),
            ("sweden_misc", 10.0, 100),
        ],
    )
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))

    exit_code = module.run_shard_batch(
        ["norway", "sweden_fetch", "eu", "sweden_misc"],
        max_parallel=2,
        baseline_path=None,
    )

    captured = capsys.readouterr().out
    assert exit_code != 0
    assert set(commands) == {"norway", "sweden_fetch", "eu", "sweden_misc"}
    assert commands[:2] == ["norway", "sweden_fetch"]
    assert "unqualified" not in captured
    assert "=== shard result table ===" in captured
    for shard in ("norway", "sweden_fetch", "eu", "sweden_misc"):
        assert shard in captured
    assert "tests/test_keep.py::test_banked" in captured
    assert "new=1" in captured or "new reds:" in captured


def test_test_shard_filters_files_when_pytest_selectors_are_supplied() -> None:
    module = _load_test_shard_module()

    selected, unknown = module.filter_filenames_by_pytest_selectors(
        ["test_a.py", "test_b.py"],
        ["--", "tests/test_b.py::test_specific", "-k", "specific"],
    )

    assert selected == ["test_b.py"]
    assert unknown == []


def test_test_shard_reports_selectors_outside_selected_shard() -> None:
    module = _load_test_shard_module()

    selected, unknown = module.filter_filenames_by_pytest_selectors(
        ["test_a.py"],
        ["tests/test_b.py"],
    )

    assert selected == []
    assert unknown == ["test_b.py"]


def test_test_shard_maps_changed_tests_to_explicit_shards() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(
        [
            "tests/test_norway_replay.py",
            "tests/test_uk_replay_adjudications.py",
        ]
    ) == ["norway", "uk"]
    assert module.affected_shards(["tests/test_ci_shards.py::test_test_shard_validate_is_clean"]) == ["tools_audit_release"]
    assert module.affected_plan(["tests/test_ci_shards.py::test_test_shard_validate_is_clean"])["paths"] == [
        {
            "path": "tests/test_ci_shards.py::test_test_shard_validate_is_clean",
            "shards": ["tools_audit_release"],
            "expanded_shards": ["tools_audit_release"],
            "reason": "test file matches explicit shard pattern",
        }
    ]


def test_test_shard_maps_poland_inventory_paths_to_bounded_shard() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/poland"]) == ["poland"]
    assert module.affected_shards(["tests/fixtures/poland"]) == ["poland"]
    assert module.affected_shards(["tests/test_poland_sources.py"]) == ["poland"]
    assert module.affected_shards(["src/lawvm/tools/pl_source_census.py"]) == ["poland"]
    assert module.affected_shards(["scripts/census_poland_amendments.py"]) == ["poland"]


def test_test_shard_maps_source_modules_to_frontend_shards() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/replay_adjudication.py"]) == sorted(
        module.expand_shard_names(["frontends", "modules"])
    )
    assert module.affected_shards(
        [
            "src/lawvm/finland/frontend_compile.py",
            "scripts/ci.sh",
        ]
    ) == [
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
        "tools_audit_release",
    ]
    assert module.affected_shards(["src/lawvm/tools/ee_replay.py"]) == [
        "estonia_replay_logic",
        "estonia_replay_semantics",
        "estonia_sources",
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/tools/eu_replay.py"]) == [
        "eu",
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/tools/finland_rulebook.py"]) == [
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
        "tools_cli_debug",
    ]


def test_test_shard_maps_uk_living_notes_to_documentation_noop() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["notes/UK_REPLAY_LIVING_SPEC.md"]) == []
    assert _without_path_expanded_shards(
        module.affected_plan(["notes/UK_REPLAY_LIVING_SPEC.md"])
    ) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": ["notes/UK_REPLAY_LIVING_SPEC.md"],
        "shards": [],
        "paths": [
            {
                "path": "notes/UK_REPLAY_LIVING_SPEC.md",
                "shards": [],
                "reason": "documentation path has no bounded pytest shard impact",
            }
        ],
    }


def test_test_shard_maps_jurisdiction_maintenance_tools() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/tools/sync_finlex_latest.py"]) == [
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
        "tools_runtime_io",
    ]
    assert module.affected_shards(["src/lawvm/tools/no_op_trace.py"]) == [
        "norway",
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/new_zealand/acquisition.py"]) == [
        "new_zealand_effects",
        "new_zealand_reports",
        "new_zealand_sources",
    ]
    assert module.affected_shards(["src/lawvm/japan/acquisition.py"]) == [
        "japan_sources"
    ]
    assert module.affected_shards(["src/lawvm/tools/sweden.py"]) == [
        *SWEDEN_EXECUTION_SHARDS,
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/tools/uk_replay.py"]) == [
        "tools_cli_debug",
        "uk",
    ]
    assert module.affected_shards(["src/lawvm/tools/evidence.py"]) == [
        *EVIDENCE_EXECUTION_SHARDS,
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/tools/evidence_claims.py"]) == [
        *EVIDENCE_EXECUTION_SHARDS,
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/tools/strict_report.py"]) == [
        *EVIDENCE_EXECUTION_SHARDS,
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/tools/us_anchor_manifest.py"]) == [
        "tools_cli_debug",
        "us_federal",
    ]


def test_test_shard_maps_core_and_dependency_changes_to_all() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/core/timeline.py"]) == ["all"]
    assert module.affected_shards(["pyproject.toml"]) == ["all"]


def test_test_shard_maps_readonly_core_audits_to_bounded_shards() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/core/cross_jurisdiction_parity.py"]) == [
        "core_tree_apply"
    ]
    assert _without_path_expanded_shards(
        module.affected_plan(["src/lawvm/core/cross_jurisdiction_parity.py"])
    ) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": ["src/lawvm/core/cross_jurisdiction_parity.py"],
        "shards": ["core_tree_apply"],
        "paths": [
            {
                "path": "src/lawvm/core/cross_jurisdiction_parity.py",
                "shards": ["core_tree_apply"],
                "reason": (
                    "known source path src/lawvm/core/cross_jurisdiction_parity.py "
                    "maps to core_tree_apply"
                ),
            }
        ],
    }


def test_test_shard_maps_only_frozen_reliance_model_files() -> None:
    module = _load_test_shard_module()
    fixture_paths = (
        "tests/fixtures/public_reliance_model/__init__.py",
        "tests/fixtures/public_reliance_model/assumption_expiry.py",
        "tests/fixtures/public_reliance_model/certificate.py",
        "tests/fixtures/public_reliance_model/queries.py",
    )

    for path in fixture_paths:
        plan = module.affected_path_plan(path)
        assert plan["shards"] == ["substrate"]
        assert plan.get("blocking") is not True

    for unknown_path in (
        "tests/fixtures/public_reliance_model/unreviewed.py",
        "tests/fixtures/public_reliance_model_unreviewed/model.py",
    ):
        unknown = module.affected_path_plan(unknown_path)
        assert unknown["blocking"] is True


def test_test_shard_maps_only_banked_legal_state_commit_model_files() -> None:
    module = _load_test_shard_module()
    fixture_paths = (
        "tests/fixtures/legal_state_commit_model/__init__.py",
        "tests/fixtures/legal_state_commit_model/account.py",
        "tests/fixtures/legal_state_commit_model/carriers.py",
        "tests/fixtures/legal_state_commit_model/store.py",
        "tests/fixtures/legal_state_commit_model/README.md",
    )

    for path in fixture_paths:
        plan = module.affected_path_plan(path)
        assert plan["shards"] == ["substrate"]
        assert plan.get("blocking") is not True
        assert "substrate" in module.affected_shards([path])

    for unknown_path in (
        "tests/fixtures/legal_state_commit_model/unreviewed.py",
        "tests/fixtures/legal_state_commit_model_unreviewed/model.py",
    ):
        unknown = module.affected_path_plan(unknown_path)
        assert unknown["blocking"] is True
        with pytest.raises(ValueError, match="cannot compute affected shards"):
            module.affected_shards([unknown_path])


def test_test_shard_maps_banked_certificate_checkers_to_both_test_owners() -> None:
    module = _load_test_shard_module()
    bank_paths = (
        "src/lawvm/substrate/__init__.py",
        "src/lawvm/substrate/certificate_checker.py",
        "src/lawvm/substrate/trace_checker.py",
        "tests/fixtures/certificate_checker_model/__init__.py",
        "tests/fixtures/certificate_checker_model/README.md",
        "tests/fixtures/certificate_checker_model/certificate_checker.py",
        "tests/fixtures/certificate_checker_model/trace_checker.py",
    )

    for path in bank_paths:
        plan = module.affected_path_plan(path)
        assert plan["shards"] == ["substrate", "tools_runtime_io"]
        assert plan.get("blocking") is not True
        assert {"substrate", "tools_runtime_io"}.issubset(
            set(module.affected_shards([path]))
        )

    for unknown_path in (
        "tests/fixtures/certificate_checker_model/unreviewed.py",
        "tests/fixtures/certificate_checker_model_unreviewed/model.py",
    ):
        assert module.affected_path_plan(unknown_path)["blocking"] is True

    assert module.TOOL_SOURCE_SHARD_PATHS[
        "src/lawvm/tools/certificate_bundle.py"
    ] == ("finland", "tools_runtime_io")


def test_test_shard_maps_repo_hygiene_and_ratchet_baselines_narrowly() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards([".gitignore"]) == ["tools_audit_release"]
    assert module.affected_shards([
        "tests/data/module_roles_baseline.json",
        "tests/data/naming_hygiene_ratchet_baseline.json",
        "tests/data/regex_ratchet_baseline.json",
    ]) == ["core_ir_contracts"]
    assert module.affected_shards([
        "src/lawvm/core/ctsf_gate.py",
        "tests/data/ctsf_gate_residual_baseline.json",
        "tests/data/ctsf_gate_ee_residual_baseline.json",
        "tests/data/ctsf_gate_eu_residual_baseline.json",
        "tests/data/ctsf_gate_no_residual_baseline.json",
        "tests/data/ctsf_gate_nz_residual_baseline.json",
        "tests/data/ctsf_gate_se_residual_baseline.json",
        "tests/data/ctsf_gate_uk_residual_baseline.json",
        "tests/data/ctsf_gate_us_residual_baseline.json",
    ]) == ["tools_ctsf_gate"]


def test_test_shard_maps_evidence_inputs_and_parser_sensor_to_direct_owners() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards([
        "data/fi/v1/evidence_policy/lawvm.fi.v1.evidence_policy.v0.json",
        "tests/data/fi_scope_confidence_producer_map_golden.json",
        "scripts/inventory_parser_smells.py",
    ]) == [
        "core_discipline_gates",
        "core_ir_contracts",
        "evidence_claims",
        "finland_replay_rules",
        "tools_bench_inventory",
        "tools_cli_debug",
    ]
    assert _without_path_expanded_shards(module.affected_plan([
        ".gitignore",
        "tests/data/regex_ratchet_baseline.json",
    ])) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": [
            ".gitignore",
            "tests/data/regex_ratchet_baseline.json",
        ],
        "shards": ["core_ir_contracts", "tools_audit_release"],
        "paths": [
            {
                "path": ".gitignore",
                "shards": ["tools_audit_release"],
                "reason": "known tooling path .gitignore maps to tools_audit_release",
            },
            {
                "path": "tests/data/regex_ratchet_baseline.json",
                "shards": ["core_ir_contracts"],
                "reason": (
                    "known source path tests/data/regex_ratchet_baseline.json "
                    "maps to core_ir_contracts"
                ),
            },
        ],
    }


def test_test_shard_maps_uk_broad_baseline_to_its_production_consumers() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["scripts/uk_broad_baseline.py"]) == [
        "finland_replay_rules",
        "uk",
    ]


def test_test_shard_maps_uk_source_first_causal_baseline_to_uk() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["scripts/uk_source_first_causal_baseline.py"]) == [
        "uk"
    ]


def test_test_shard_maps_legacy_uk_effect_fetcher_to_uk() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["scripts/uk_fetch_effects.py"]) == ["uk"]


def test_test_shard_maps_nested_test_paths_by_relative_test_name() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["tests/substrate/test_canonical_json.py"]) == [
        "substrate"
    ]


def test_test_shard_maps_result_containment_fixture_paths_exactly() -> None:
    module = _load_test_shard_module()
    fixture_paths = (
        "tests/fixtures/result_containment_model/__init__.py",
        "tests/fixtures/result_containment_model/result_containment.py",
        "tests/fixtures/result_containment_model/README.md",
    )
    expected_shards = ["core_compile_projection", "core_discipline_gates"]

    for path in fixture_paths:
        assert module.affected_shards([path]) == expected_shards
    assert module.affected_shards(list(fixture_paths)) == expected_shards
    assert module.affected_shards(
        ["src/lawvm/core/result_containment.py"]
    ) == ["all"]

    for unowned_sibling in (
        "tests/fixtures/result_containment_model/unowned_helper.py",
        "tests/fixtures/result_containment_model/unowned_document.md",
    ):
        with pytest.raises(ValueError, match=re.escape(unowned_sibling)):
            module.affected_shards([unowned_sibling])


def test_test_shard_maps_finland_source_defect_fixes_to_bounded_fi_shards() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(
        ["data/finland/reference_successor_promotion_claims_fi.jsonl"]
    ) == ["core_surface_semantic"]
    assert module.affected_shards(
        [
            "data/finland/source_defect_fixes_fi.yaml",
            "tests/test_fi_replay_products.py",
        ]
    ) == [
        "finland_replay_products_core",
        "finland_replay_rules",
    ]
    assert _without_path_expanded_shards(module.affected_plan(
        ["data/finland/source_defect_fixes_fi.yaml"]
    )) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": ["data/finland/source_defect_fixes_fi.yaml"],
        "shards": [
            "finland_replay_products_core",
            "finland_replay_rules",
        ],
        "paths": [
            {
                "path": "data/finland/source_defect_fixes_fi.yaml",
                "shards": [
                    "finland_replay_products_core",
                    "finland_replay_rules",
                ],
                "reason": (
                    "known frontend prefix data/finland/source_defect_fixes_fi.yaml maps "
                    "to finland_replay_products_core, finland_replay_rules"
                ),
            }
        ],
    }


def test_test_shard_maps_shared_non_core_modules_to_bounded_shards() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/contracts.py"]) == [
        *CORE_EXECUTION_SHARDS_SORTED,
    ]
    assert module.affected_shards(["src/lawvm/graph_build.py"]) == [
        *CORE_EXECUTION_SHARDS_SORTED,
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/semantic/model.py"]) == [
        "core_compile_projection",
        "core_discipline_gates",
        "core_ir_contracts",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "core_tree_apply",
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
        "producer_closed_owners",
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/xml_ingest.py"]) == [
        "core_compile_projection",
        "core_discipline_gates",
        "core_ir_contracts",
        "core_materialization_invariants",
        "core_replay_timeline",
        "core_surface_semantic",
        "core_tree_apply",
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
        "producer_closed_owners",
        "tools_cli_debug",
    ]
    assert module.affected_shards(["src/lawvm/us_federal/bootstrap.py"]) == ["us_federal"]


@pytest.mark.parametrize("path", [
    "src/lawvm/finland/spec_ledger_catalog_meta.py",
    "src/lawvm/finland/spec_ledger_catalog_supplement.py",
    "src/lawvm/uk_legislation/spec_ledger_catalog.py",
    "src/lawvm/new_zealand/spec_ledger_adapter.py",
    "src/lawvm/us_federal/spec_ledger_catalog.py",
])
def test_frontend_ledger_changes_exercise_the_public_report(path: str) -> None:
    module = _load_test_shard_module()
    frontend = module.affected_shards([str(Path(path).parent)])
    assert set(module.affected_shards([path])) == {*frontend, "tools_cli_debug"}


def test_test_shard_maps_vocab02_baseline_to_its_gate() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(
        ["tests/data/vocab02_bare_confidence_baseline.json"]
    ) == ["core_discipline_gates"]
    assert set(module.affected_shards(["src/lawvm/us_federal/us_ordering.py"])).isdisjoint({
        "eu",
        "sweden_fetch",
        "sweden_misc",
    })


@pytest.mark.parametrize(
    ("path", "consumer"),
    [
        ("tests/data/frozen_residue_sensor_frontier.json", "tests/test_frozen_residue_sensors_ratchet.py"),
        ("notes/UK_LEGAL_ADDRESS_INVENTORY.json", "tests/test_uk_address_inventory.py"),
        ("notes/UK_MANUAL_CLAIM_CARRIER_INVENTORY.json", "tests/test_uk_manual_claim_carrier_inventory.py"),
    ],
)
def test_machine_read_inventories_select_their_consumers(path: str, consumer: str) -> None:
    module = _load_test_shard_module()
    required = module.affected_shards([consumer])
    assert required
    assert module.affected_shards([path]) == required


def test_test_shard_affected_plan_ignores_documentation_paths() -> None:
    module = _load_test_shard_module()

    assert _without_path_expanded_shards(module.affected_plan(["notes/ARCHITECTURE.md"])) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": ["notes/ARCHITECTURE.md"],
        "shards": [],
        "paths": [
            {
                "path": "notes/ARCHITECTURE.md",
                "shards": [],
                "reason": "documentation path has no bounded pytest shard impact",
            }
        ],
    }
    assert module.affected_shards(["docs/getting-started.md"]) == []
    assert module.affected_shards(["notes/EU_STRUCTURAL_INGESTION_ROADMAP.md"]) == []
    assert module.affected_shards(["jurisdictions/us/spec/DRY_RUN_FINDINGS.md"]) == []
    assert module.affected_shards(["jurisdictions/eu/README.md"]) == []
    assert module.affected_shards(["jurisdictions/uk/manifests/draft_sources.json"]) == ["uk"]
    assert module.affected_shards(["jurisdictions/us/bench/us_bench_corpus.csv"]) == ["us_federal"]
    assert module.affected_shards(["jurisdictions/switzerland/spec/README.md"]) == []
    assert module.affected_shards(["README.md"]) == []
    assert module.affected_shards(["AGENTS.md"]) == []
    assert module.affected_shards(["CHANGELOG.md"]) == []
    assert module.affected_shards(["LICENSE"]) == []
    assert module.affected_shards(
        [
            "src/lawvm/us_federal/dry_run.py",
            "notes/DEFERRED_ROADMAP.md",
        ]
    ) == ["us_federal"]
    assert module.affected_shards(
        [
            "src/lawvm/eu/pipeline.py",
            "notes/EU_STRUCTURAL_INGESTION_ROADMAP.md",
        ]
    ) == ["eu"]
    assert module.affected_shards(
        [
            "src/lawvm/us_federal/dry_run.py",
            "docs/getting-started.md",
        ]
    ) == ["us_federal"]


def test_test_shard_affected_plan_explains_core_and_dependency_all() -> None:
    module = _load_test_shard_module()

    assert _without_path_expanded_shards(module.affected_plan(
        [
            "src/lawvm/core/timeline.py",
            "uv.lock",
        ]
    )) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": [
            "src/lawvm/core/timeline.py",
            "uv.lock",
        ],
        "shards": ["all"],
        "paths": [
            {
                "path": "src/lawvm/core/timeline.py",
                "shards": ["all"],
                "reason": "core/dependency prefix src/lawvm/core/ forces all affected shards",
            },
            {
                "path": "uv.lock",
                "shards": ["all"],
                "reason": "global dependency change forces all affected shards",
            },
        ],
    }


def test_test_shard_affected_plan_explains_frontend_and_tool_shards() -> None:
    module = _load_test_shard_module()

    assert _without_path_expanded_shards(module.affected_plan(
        [
            "src/lawvm/finland/frontend_compile.py",
            "src/lawvm/tools/no_op_trace.py",
            "src/lawvm/tools/uk_replay.py",
            "scripts/ci.sh",
        ]
    )) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": [
            "src/lawvm/finland/frontend_compile.py",
            "src/lawvm/tools/no_op_trace.py",
            "src/lawvm/tools/uk_replay.py",
            "scripts/ci.sh",
        ],
        "shards": [
            "finland_parse_payload",
            "finland_replay_compile",
            "finland_replay_grafter",
            "finland_replay_products_core",
            "finland_replay_products_support",
            "finland_replay_rules",
            "finland_sources",
            "norway",
            "tools_audit_release",
            "tools_cli_debug",
            "uk",
        ],
        "paths": [
            {
                "path": "src/lawvm/finland/frontend_compile.py",
                "shards": ["finland"],
                "reason": "known frontend prefix src/lawvm/finland/ maps to finland",
            },
            {
                "path": "src/lawvm/tools/no_op_trace.py",
                "shards": ["norway", "tools_cli_debug"],
                "reason": (
                    "known tool source path src/lawvm/tools/no_op_trace.py maps to "
                    "norway, tools_cli_debug"
                ),
            },
            {
                "path": "src/lawvm/tools/uk_replay.py",
                "shards": ["uk", "tools_cli_debug"],
                "reason": (
                    "known tool source path src/lawvm/tools/uk_replay.py maps to "
                    "uk, tools_cli_debug"
                ),
            },
            {
                "path": "scripts/ci.sh",
                "shards": ["tools_audit_release"],
                "reason": "known tooling path scripts/ci.sh maps to tools_audit_release",
            },
        ],
    }


def test_test_shard_affected_plan_exposes_expanded_execution_shards() -> None:
    module = _load_test_shard_module()

    plan = module.affected_plan(
        [
            "src/lawvm/finland/frontend_compile.py",
            "src/lawvm/estonia/grafter.py",
            "src/lawvm/tools/uk_replay.py",
        ]
    )

    assert plan["paths"][0]["shards"] == ["finland"]
    assert plan["paths"][0]["expanded_shards"] == [
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
    ]
    assert plan["paths"][1]["shards"] == ["estonia"]
    assert plan["paths"][1]["expanded_shards"] == ["estonia_replay_logic", "estonia_replay_semantics", "estonia_sources"]
    assert plan["paths"][2]["shards"] == ["uk", "tools_cli_debug"]
    assert plan["paths"][2]["expanded_shards"] == [
        "tools_cli_debug",
        "uk",
    ]
    assert plan["shards"] == [
        "estonia_replay_logic",
        "estonia_replay_semantics",
        "estonia_sources",
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
        "tools_cli_debug",
        "uk",
    ]


def test_test_shard_affected_plan_explains_shared_non_core_shards() -> None:
    module = _load_test_shard_module()

    assert _without_path_expanded_shards(module.affected_plan(
        [
            "src/lawvm/semantic/model.py",
            "src/lawvm/xml_ingest.py",
            "src/lawvm/graph_build.py",
            "src/lawvm/contracts.py",
            "src/lawvm/us_federal/bootstrap.py",
        ]
    )) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": [
            "src/lawvm/semantic/model.py",
            "src/lawvm/xml_ingest.py",
            "src/lawvm/graph_build.py",
            "src/lawvm/contracts.py",
            "src/lawvm/us_federal/bootstrap.py",
        ],
        "shards": [
            "core_compile_projection",
            "core_discipline_gates",
            "core_ir_contracts",
            "core_materialization_invariants",
            "core_replay_timeline",
            "core_surface_semantic",
            "core_tree_apply",
            "finland_parse_payload",
            "finland_replay_compile",
            "finland_replay_grafter",
            "finland_replay_products_core",
            "finland_replay_products_support",
            "finland_replay_rules",
            "finland_sources",
            "producer_closed_owners",
            "tools_cli_debug",
            "us_federal",
        ],
        "paths": [
            {
                "path": "src/lawvm/semantic/model.py",
                "shards": ["core", "finland", "tools_cli_debug"],
                "reason": "known frontend prefix src/lawvm/semantic/ maps to core, finland, tools_cli_debug",
            },
            {
                "path": "src/lawvm/xml_ingest.py",
                "shards": ["core", "finland", "tools_cli_debug"],
                "reason": "known frontend prefix src/lawvm/xml_ingest.py maps to core, finland, tools_cli_debug",
            },
            {
                "path": "src/lawvm/graph_build.py",
                "shards": ["core", "tools_cli_debug"],
                "reason": "known frontend prefix src/lawvm/graph_build.py maps to core, tools_cli_debug",
            },
            {
                "path": "src/lawvm/contracts.py",
                "shards": ["core"],
                "reason": "known frontend prefix src/lawvm/contracts.py maps to core",
            },
            {
                "path": "src/lawvm/us_federal/bootstrap.py",
                "shards": ["us_federal"],
                "reason": "known frontend prefix src/lawvm/us_federal/ maps to us_federal",
            },
        ],
    }


def test_test_shard_affected_plan_explains_excluded_all_and_unknown_blocking() -> None:
    module = _load_test_shard_module()

    shared_plan = _without_path_expanded_shards(
        module.affected_plan(["AGENTS.md", "src/lawvm/corpus_store.py"])
    )
    assert "blocking_paths" not in shared_plan
    assert shared_plan["paths"] == [
        {
            "path": "AGENTS.md",
            "shards": [],
            "reason": "documentation path has no bounded pytest shard impact",
        },
        {
            "path": "src/lawvm/corpus_store.py",
            "shards": ["frontends", "modules"],
            "reason": "known source path src/lawvm/corpus_store.py maps to frontends, modules",
        },
    ]

    # Directory selectors are valid for explicit source-support prefixes: a
    # fixture-only change should select its owning shard without requiring the
    # caller to enumerate every file below the directory.
    assert module.affected_shards(["tests/fi_conformance_corpus"]) == [
        "finland_sources",
    ]
    with pytest.raises(ValueError, match="fi_conformance_corpus_old"):
        module.affected_shards(["tests/fi_conformance_corpus_old"])

    assert module.affected_shards(
        [
            "src/lawvm/finland/frontend_compile.py",
            "notes/ARCHITECTURE.md",
        ]
    ) == [
        "finland_parse_payload",
        "finland_replay_compile",
        "finland_replay_grafter",
        "finland_replay_products_core",
        "finland_replay_products_support",
        "finland_replay_rules",
        "finland_sources",
    ]
    assert module.affected_shards(["data/uk/manual_claims/ukpga__1970__9.json"]) == ["uk"]
    assert module.affected_shards(
        [
            "src/lawvm/finland/frontend_compile.py",
            "tests/test_fi_citation_routing.py",
        ]
    ) == ["all"]
    assert _without_path_expanded_shards(module.affected_plan(
        [
            "notes/ARCHITECTURE.md",
            "tests/test_fi_citation_routing.py",
        ]
    )) == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": [
            "notes/ARCHITECTURE.md",
            "tests/test_fi_citation_routing.py",
        ],
        "shards": ["all"],
        "paths": [
            {
                "path": "notes/ARCHITECTURE.md",
                "shards": [],
                "reason": "documentation path has no bounded pytest shard impact",
            },
            {
                "path": "tests/test_fi_citation_routing.py",
                "shards": ["all"],
                "reason": "excluded test: large skip-heavy/gold-style corpus route inventory; run all affected shards",
            },
        ],
    }
    unknown_plan = _without_path_expanded_shards(
        module.affected_plan(["assets/new_fixture.bin"])
    )
    assert unknown_plan == {
        "kind": "lawvm_pytest_affected_shards",
        "input_paths": ["assets/new_fixture.bin"],
        "shards": [],
        "blocking_paths": [
            {
                "path": "assets/new_fixture.bin",
                "shards": [],
                "reason": "unknown path is not mapped to a bounded shard",
                "blocking": True,
                "fix": (
                    "add an affected-shard mapping in scripts/test_shard.py, or run "
                    "./scripts/ci.sh / ./scripts/ci.sh --shards 'frontends modules' explicitly"
                ),
            }
        ],
        "paths": [
            {
                "path": "assets/new_fixture.bin",
                "shards": [],
                "reason": "unknown path is not mapped to a bounded shard",
                "blocking": True,
                "fix": (
                    "add an affected-shard mapping in scripts/test_shard.py, or run "
                    "./scripts/ci.sh / ./scripts/ci.sh --shards 'frontends modules' explicitly"
                ),
            }
        ],
    }
    with pytest.raises(ValueError, match="assets/new_fixture.bin"):
        module.affected_shards(["assets/new_fixture.bin"])


def test_test_shard_affected_cli_rejects_unknown_paths() -> None:
    root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        ["./scripts/test_shard.sh", "affected", "assets/new_fixture.bin"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 2
    assert "Cannot compute --affected shard set for unknown path" in result.stderr
    assert "assets/new_fixture.bin" in result.stderr
    assert "add an affected-shard mapping" in result.stderr


def test_test_shard_affected_cli_rejects_unmapped_tooling_paths() -> None:
    root = Path(__file__).resolve().parents[1]

    for path in ("scripts/new_tool.py", "src/lawvm/tools/new_tool.py"):
        result = subprocess.run(
            ["./scripts/test_shard.sh", "affected", path],
            cwd=root,
            text=True,
            capture_output=True,
            check=False,
        )

        assert result.returncode == 2
        assert path in result.stderr
        assert "no explicit affected-shard mapping" in result.stderr


def test_document_projection_paths_have_bounded_affected_owners() -> None:
    """New document/projection surfaces cannot bypass the affected gate."""

    module = _load_test_shard_module()
    assert module.affected_shards(
        [
            "scripts/audit_fi_document_invariants.py",
            "src/lawvm/tools/fi_document_invariant_audit.py",
        ]
    ) == ["core_compile_projection"]
    assert module.affected_shards(["viewer/statute-timeline-manifest.json"]) == [
        "api",
        "core_compile_projection",
    ]


def test_test_shard_tool_source_paths_are_exact_not_prefix_wildcards() -> None:
    module = _load_test_shard_module()

    assert module.affected_shards(["src/lawvm/tools/no_op_trace.py"]) == [
        "norway",
        "tools_cli_debug",
    ]
    with pytest.raises(ValueError, match="src/lawvm/tools/no_new_probe.py"):
        module.affected_shards(["src/lawvm/tools/no_new_probe.py"])


def test_test_shard_tool_source_mapping_covers_every_existing_tool_file_once() -> None:
    module = _load_test_shard_module()
    repo_root = Path(__file__).resolve().parents[1]
    tool_files = {
        str(path.relative_to(repo_root)).replace("\\", "/")
        for path in (repo_root / "src" / "lawvm" / "tools").glob("*.py")
    }
    grouped_paths = [
        path
        for paths in module.TOOL_SOURCE_SHARD_GROUPS.values()
        for path in paths
    ] + list(module._GENERAL_TOOL_SOURCE_PATHS)

    assert sorted(grouped_paths) == sorted(set(grouped_paths))
    assert set(grouped_paths) == tool_files
    assert set(module.TOOL_SOURCE_SHARD_PATHS) == tool_files


def test_ci_sharded_accepts_explicit_shard_flags_and_rejects_affected_mix() -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "ci_sharded.sh"

    assert subprocess.run(["bash", "-n", str(script)], check=False).returncode == 0
    help_result = subprocess.run(
        [str(script), "--help"],
        check=False,
        cwd=root,
        text=True,
        capture_output=True,
    )
    assert help_result.returncode == 0
    assert "--shard norway" in help_result.stdout
    assert "--shards \"norway sweden eu\"" in help_result.stdout
    assert "--shards \"frontends modules\"" in help_result.stdout
    assert "LAWVM_CI_TIMING_JSONL=0" in help_result.stdout
    assert "LAWVM_CI_TIMING_HISTORY_JSONL" in help_result.stdout
    assert "LAWVM_CI_TIMING_RUN_ID" in help_result.stdout

    conflict_result = subprocess.run(
        [str(script), "--affected", "tests/test_ci_shards.py", "--shard", "tools"],
        check=False,
        cwd=root,
        text=True,
        capture_output=True,
    )
    assert conflict_result.returncode == 2
    assert "--affected cannot be combined with --shard/--shards" in conflict_result.stderr

    bare_affected_result = subprocess.run(
        [str(script), "--affected"],
        check=False,
        cwd=root,
        text=True,
        capture_output=True,
    )
    assert bare_affected_result.returncode == 2
    assert "--affected requires at least one path" in bare_affected_result.stderr
    assert "run ./scripts/ci.sh" in bare_affected_result.stderr


def test_ci_sharded_docs_only_affected_is_noop_green() -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "ci_sharded.sh"

    result = subprocess.run(
        [
            str(script),
            "--affected",
            "notes/DEFERRED_ROADMAP.md",
            "jurisdictions/us/spec/DRY_RUN_FINDINGS.md",
            "README.md",
            "AGENTS.md",
        ],
        check=False,
        cwd=root,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0
    assert "=== [affected docs-only] no CI execution required ===" in result.stdout
    assert "Selected shards: (none)" in result.stdout
    assert "=== SHARDED CI GREEN ===" in result.stdout
    assert "=== [1/6] ruff check ===" not in result.stdout
    assert "=== [6/6] release hygiene ===" not in result.stdout


def test_durable_failure_resource_evidence_routes_are_exact() -> None:
    module = _load_test_shard_module()
    fixture_paths = (
        "tests/fixtures/durable_failure_resource_models/__init__.py",
        "tests/fixtures/durable_failure_resource_models/durable_op_failure/__init__.py",
        "tests/fixtures/durable_failure_resource_models/durable_op_failure/protocol.py",
        "tests/fixtures/durable_failure_resource_models/durable_op_failure/stage_durable_write.py",
        "tests/fixtures/durable_failure_resource_models/resource_budget/__init__.py",
        "tests/fixtures/durable_failure_resource_models/resource_budget/protocol.py",
        "tests/fixtures/durable_failure_resource_models/README.md",
        "tests/fixtures/durable_failure_resource_models/golden_expectations.json",
    )
    for path in fixture_paths:
        assert module.SOURCE_SHARD_PATHS[path] == ("evidence_claims",)
        assert module.affected_shards([path]) == ["evidence_claims"]
    assert module.affected_shards(
        ["tests/test_durable_op_failure_and_resource_budget.py"]
    ) == ["evidence_claims"]
    assert module.affected_shards(fixture_paths) == ["evidence_claims"]
    assert module.affected_shards(
        [
            *fixture_paths,
            "tests/test_durable_op_failure_and_resource_budget.py",
        ]
    ) == ["evidence_claims"]

    for unknown_path in (
        "tests/fixtures/durable_failure_resource_models/unlisted.py",
        "tests/fixtures/durable_failure_resource_models/unlisted.md",
        "tests/fixtures/durable_failure_resource_models/unlisted.json",
        "tests/fixtures/durable_failure_resource_models/sibling",
    ):
        assert module.affected_path_plan(unknown_path)["blocking"] is True
        with pytest.raises(ValueError, match="cannot compute affected shards"):
            module.affected_shards([unknown_path])

    for retired_path in (
        "src/lawvm/core/durable_op_failure/__init__.py",
        "src/lawvm/core/durable_op_failure/protocol.py",
        "src/lawvm/core/durable_op_failure/stage_durable_write.py",
        "src/lawvm/core/resource_budget/__init__.py",
        "src/lawvm/core/resource_budget/protocol.py",
    ):
        assert module.affected_shards([retired_path]) == ["all"]


def _junit_case(file_name: str, name: str, *, failure: str | None = None, skipped: str | None = None) -> str:
    body = ""
    if failure is not None:
        body = f'<failure message="{failure}">trace</failure>'
    elif skipped is not None:
        body = f'<skipped message="{skipped}"/>'
    return (
        f'<testcase classname="tests.{file_name[:-3]}" name="{name}" file="tests/{file_name}">'
        f"{body}</testcase>"
    )


def _junit_suite(cases: list[str]) -> str:
    return "<testsuite>" + "".join(cases) + "</testsuite>"


def test_parallel_shard_batch_classifies_baseline_reds_from_fake_shards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_test_shard_module()
    junit_dir = tmp_path / "junit"
    junit_dir.mkdir()
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        module.ci_baseline_reds.dump_baseline(
            (
                module.ci_baseline_reds.BaselineRed(
                    "tests/test_keep.py::test_inherited",
                    "AssertionError: banked red",
                ),
                module.ci_baseline_reds.BaselineRed(
                    "tests/test_keep.py::test_skip",
                    "AssertionError: used to fail",
                ),
                module.ci_baseline_reds.BaselineRed(
                    "tests/test_keep.py::test_gone",
                    "AssertionError: missing now",
                ),
            )
        ),
        encoding="utf-8",
    )
    suites = {
        "sweden_fetch": _junit_suite(
            [
                _junit_case("test_keep.py", "test_inherited", failure="AssertionError: banked red"),
                _junit_case("test_keep.py", "test_skip", skipped="later"),
                _junit_case("test_keep.py", "test_gone"),
                _junit_case("test_keep.py", "test_ok"),
            ]
        ),
        "eu": _junit_suite(
            [
                _junit_case("test_keep.py", "test_new", failure="AssertionError: fresh red"),
                _junit_case("test_keep.py", "test_other"),
            ]
        ),
    }

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 1

        def communicate(self) -> tuple[str, None]:
            shard = self.command[-1]
            (junit_dir / f"{shard}.xml").write_text(suites[shard], encoding="utf-8")
            return (f"shard-log:{shard}\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    monkeypatch.setattr(module.subprocess, "Popen", lambda command, **_: _FakeProcess(command))
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    monkeypatch.setenv("LAWVM_CI_JUNIT_DIR", str(junit_dir))
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(module, history_path, [("sweden_fetch", 2.0, 100), ("eu", 1.0, 100)])
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))

    blocked = module.run_shard_batch(
        ["sweden_fetch", "eu"],
        max_parallel=2,
        baseline_path=str(baseline),
        allow_baseline_reds=True,
    )
    waived_text = capsys.readouterr().out
    assert blocked != 0
    assert "tests/test_keep.py::test_inherited" in waived_text
    assert "tests/test_keep.py::test_new" in waived_text
    assert "tests/test_keep.py::test_gone" in waived_text
    assert "tests/test_keep.py::test_skip" in waived_text
    assert "not an improvement" in waived_text
    assert "improved" not in waived_text
    assert "sweden_fetch" in waived_text and "eu" in waived_text
    assert "duration_s" in waived_text

    # The same inherited red, with the new red removed, is waived only by the flag.
    suites["eu"] = _junit_suite([_junit_case("test_keep.py", "test_other")])

    def _pop_again(command: list[str], **_: object) -> _FakeProcess:
        process = _FakeProcess(command)
        process.returncode = 0 if command[-1] == "eu" else 1
        return process

    monkeypatch.setattr(module.subprocess, "Popen", _pop_again)
    still_blocked = module.run_shard_batch(
        ["sweden_fetch", "eu"],
        max_parallel=2,
        baseline_path=str(baseline),
        allow_baseline_reds=False,
    )
    capsys.readouterr()
    waived = module.run_shard_batch(
        ["sweden_fetch", "eu"],
        max_parallel=2,
        baseline_path=str(baseline),
        allow_baseline_reds=True,
    )
    waived_only = capsys.readouterr().out
    assert still_blocked != 0
    assert waived == 0
    assert "disappeared ledger ids (retained, not an improvement): 1" in waived_only
    assert "newly skipped ledger ids (retained, not an improvement): 1" in waived_only

    changed = tmp_path / "changed.json"
    changed.write_text(
        module.ci_baseline_reds.dump_baseline(
            (
                module.ci_baseline_reds.BaselineRed(
                    "tests/test_keep.py::test_inherited",
                    "AssertionError: banked red",
                ),
            )
        ),
        encoding="utf-8",
    )
    suites["sweden_fetch"] = _junit_suite(
        [_junit_case("test_keep.py", "test_inherited", failure="AssertionError: different red")]
    )
    suites["eu"] = _junit_suite([_junit_case("test_keep.py", "test_other")])
    signature_exit = module.run_shard_batch(
        ["sweden_fetch", "eu"],
        max_parallel=2,
        baseline_path=str(changed),
        allow_baseline_reds=True,
    )
    signature_text = capsys.readouterr().out
    assert signature_exit != 0
    assert "signature changed" in signature_text
    assert "AssertionError: different red" in signature_text


def test_baseline_regenerate_retains_disappeared_and_skipped_ids(tmp_path: Path) -> None:
    module = _load_test_shard_module()
    ledger = module.ci_baseline_reds
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        ledger.dump_baseline(
            (
                ledger.BaselineRed("tests/test_keep.py::test_inherited", "AssertionError: banked red"),
                ledger.BaselineRed("tests/test_keep.py::test_skip", "AssertionError: used to fail"),
                ledger.BaselineRed("tests/test_keep.py::test_gone", "AssertionError: missing now"),
                ledger.BaselineRed("tests/test_keep.py::test_drift", "AssertionError: banked red"),
            )
        ),
        encoding="utf-8",
    )
    junit = tmp_path / "sweden_fetch.xml"
    junit.write_text(
        _junit_suite(
            [
                _junit_case("test_keep.py", "test_inherited", failure="AssertionError: banked red"),
                _junit_case("test_keep.py", "test_skip", skipped="later"),
                _junit_case("test_keep.py", "test_new", failure="AssertionError: fresh red"),
                _junit_case("test_keep.py", "test_drift", failure="AssertionError: different red"),
                _junit_case("test_keep.py", "test_ok"),
            ]
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    exit_code = ledger.main(
        [
            "regenerate",
            "--baseline",
            str(baseline),
            "--junit",
            str(junit),
            "--out",
            str(out),
        ]
    )
    assert exit_code == 0
    written = ledger.load_baseline(out)
    by_id = {item.node_id: item.signature for item in written}
    assert by_id["tests/test_keep.py::test_gone"] == "AssertionError: missing now"
    assert by_id["tests/test_keep.py::test_skip"] == "AssertionError: used to fail"
    assert by_id["tests/test_keep.py::test_drift"] == "AssertionError: banked red"
    assert by_id["tests/test_keep.py::test_new"] == "AssertionError: fresh red"
    assert by_id["tests/test_keep.py::test_inherited"] == "AssertionError: banked red"


def test_unattributed_shard_error_is_not_a_disappeared_baseline_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module = _load_test_shard_module()
    baseline = tmp_path / "baseline.json"
    baseline.write_text(
        module.ci_baseline_reds.dump_baseline(
            (module.ci_baseline_reds.BaselineRed("tests/test_keep.py::test_gone", "AssertionError: missing now"),)
        ),
        encoding="utf-8",
    )

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 1

        def communicate(self) -> tuple[str, None]:
            return ("runner blew up\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    monkeypatch.setattr(module.subprocess, "Popen", lambda command, **_: _FakeProcess(command))
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    monkeypatch.setenv("LAWVM_CI_BASELINE_REDS", "0")
    history_path = tmp_path / "history.jsonl"
    _write_shard_history(module, history_path, [("sweden_fetch", 1.0, 100)])
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))

    exit_code = module.run_shard_batch(
        ["sweden_fetch"],
        max_parallel=1,
        baseline_path=str(baseline),
        allow_baseline_reds=True,
    )
    captured = capsys.readouterr().out
    assert exit_code != 0
    assert "disappearance not assessed" in captured
    assert "tests/test_keep.py::test_gone" not in captured
    assert "unattributed shard error: sweden_fetch" in captured


def _run_baseline_selection(
    module: Any,
    work: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    banked: tuple[str, ...],
    suites: dict[str, str],
    produce_junit: bool = True,
) -> tuple[int, str]:
    """Run the shard batch over fake shards whose junit bodies are ``suites``."""

    work.mkdir(parents=True, exist_ok=True)
    junit_dir = work / "junit"
    junit_dir.mkdir()
    baseline = work / "baseline.json"
    baseline.write_text(
        module.ci_baseline_reds.dump_baseline(
            tuple(
                module.ci_baseline_reds.BaselineRed(node_id, "AssertionError: banked red")
                for node_id in banked
            )
        ),
        encoding="utf-8",
    )

    class _FakeProcess:
        def __init__(self, command: list[str]) -> None:
            self.command = command
            self.pid = os.getpid()
            self.returncode = 0

        def communicate(self) -> tuple[str, None]:
            shard = self.command[-1]
            if produce_junit:
                (junit_dir / f"{shard}.xml").write_text(suites[shard], encoding="utf-8")
            return (f"shard-log:{shard}\n", None)

        def terminate(self) -> None:
            self.returncode = 143

    monkeypatch.setattr(module.subprocess, "Popen", lambda command, **_: _FakeProcess(command))
    monkeypatch.setenv("LAWVM_CI_MEMCAP", "16G")
    monkeypatch.setenv("LAWVM_CI_SYSTEMD_SCOPE", "16G")
    monkeypatch.setenv("LAWVM_CI_JUNIT_DIR", str(junit_dir))
    history_path = work / "history.jsonl"
    _write_shard_history(module, history_path, [(shard, 1.0, 100) for shard in suites])
    monkeypatch.setenv("LAWVM_CI_TIMING_HISTORY_JSONL", str(history_path))
    exit_code = module.run_shard_batch(list(suites), max_parallel=1, baseline_path=str(baseline))
    return exit_code, capsys.readouterr().out


def test_banked_id_outside_the_completed_selection_is_not_disappeared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A selection that never collected the banked node says nothing about it."""

    module = _load_test_shard_module()
    banked = "tests/test_fi_apply.py::test_not_selected"
    exit_code, text = _run_baseline_selection(
        module,
        tmp_path,
        monkeypatch,
        capsys,
        banked=(banked,),
        suites={
            "finland_parse_payload": _junit_suite([_junit_case("test_ci_shards.py", "test_unrelated")])
        },
    )

    assert exit_code == 0
    assert "disappeared ledger ids (retained, not an improvement): 0" in text
    assert (
        "banked ids outside the selected test population (retained, not an improvement): 1"
        in text
    )
    disappeared_section, _, outside_section = text.partition(
        "banked ids outside the selected test population"
    )
    assert banked in outside_section
    assert banked not in disappeared_section


def test_banked_id_observed_passing_is_reported_disappeared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only a banked node the completed selection ran and passed has disappeared."""

    module = _load_test_shard_module()
    banked = "tests/test_fi_apply.py::test_banked"
    exit_code, text = _run_baseline_selection(
        module,
        tmp_path,
        monkeypatch,
        capsys,
        banked=(banked,),
        suites={
            "finland_parse_payload": _junit_suite(
                [
                    _junit_case("test_fi_apply.py", "test_banked"),
                    _junit_case("test_ci_shards.py", "test_unrelated"),
                ]
            )
        },
    )

    assert exit_code == 0
    assert (
        "disappeared ledger ids (retained, not an improvement): 1 "
        "(observed passing in the selected population)" in text
    )
    assert (
        "banked ids outside the selected test population (retained, not an improvement): 0"
        in text
    )
    assert banked in text.partition("banked ids outside the selected test population")[0]


def test_skipped_or_unaccounted_bank_ids_are_not_disappeared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A named skip is newly skipped, and missing node-id evidence is unjudged."""

    module = _load_test_shard_module()
    skipped = "tests/test_fi_apply.py::test_skipped"
    exit_code, text = _run_baseline_selection(
        module,
        tmp_path,
        monkeypatch,
        capsys,
        banked=(skipped,),
        suites={
            "finland_parse_payload": _junit_suite(
                [_junit_case("test_fi_apply.py", "test_skipped", skipped="needs archive")]
            )
        },
    )

    assert exit_code == 0
    assert "disappeared ledger ids (retained, not an improvement): 0" in text
    assert "newly skipped ledger ids (retained, not an improvement): 1" in text
    assert skipped in text.partition("newly skipped ledger ids")[2]

    unaccounted = "tests/test_fi_apply.py::test_unaccounted"
    exit_code, text = _run_baseline_selection(
        module,
        tmp_path / "incomplete",
        monkeypatch,
        capsys,
        banked=(unaccounted,),
        suites={
            "finland_parse_payload": _junit_suite([_junit_case("test_ci_shards.py", "test_unrelated")])
        },
        produce_junit=False,
    )

    assert exit_code == 0
    assert "disappearance not assessed: shard account incomplete; unjudged ledger ids: 1" in text
    assert "disappeared ledger ids" not in text
    assert unaccounted not in text


def test_ci_sharded_keeps_static_stages_and_later_shards() -> None:
    root = Path(__file__).resolve().parents[1]
    script = (root / "scripts" / "ci_sharded.sh").read_text(encoding="utf-8")
    canonical = (root / "scripts" / "ci.sh").read_text(encoding="utf-8")
    ruff_at = script.index("=== [1/6] ruff check ===")
    green_at = script.rindex('echo "=== SHARDED CI GREEN ==="')
    body = script[ruff_at:green_at]
    assert "exit 1" not in body
    assert "record_stage_failure" in body
    assert "ci_baseline_reds.py gate" in body
    assert "--allow-baseline-reds" in script
    assert "LAWVM_CI_PARALLEL_SHARDS=4" in canonical
    assert 'CI_MEMCAP="${LAWVM_CI_AGGREGATE_MEMCAP:-${LAWVM_CI_MEMCAP:-32G}}"' in canonical
    syntax = subprocess.run(["bash", "-n", str(root / "scripts" / "ci_sharded.sh")], check=False)
    assert syntax.returncode == 0
