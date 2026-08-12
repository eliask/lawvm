"""Fail-loud coverage for the HE branch Parquet projection boundaries."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import lawvm.tools.export_fi_he_branch_ops as branch_ops


def _enable_fake_farchive(monkeypatch: pytest.MonkeyPatch, fake_module: object) -> None:
    """Make the production projection path use a hermetic farchive module."""
    original_find_spec = branch_ops.importlib.util.find_spec
    original_import_module = branch_ops.importlib.import_module

    def find_spec(name: str, package: str | None = None):
        if name == "pyarrow":
            return object()
        return original_find_spec(name, package)

    def import_module(name: str, package: str | None = None):
        if name == "farchive":
            return fake_module
        return original_import_module(name, package)

    monkeypatch.setattr(branch_ops.importlib.util, "find_spec", find_spec)
    monkeypatch.setattr(branch_ops.importlib, "import_module", import_module)


def test_farchive_read_failure_has_typed_witness_on_production_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    locator = "akn/fi/doc/government-proposal/2024/1/fin@/main.xml"

    class FakeArchive:
        def __init__(self, path: str) -> None:
            self.path = path

        def locators(self) -> list[str]:
            return [locator]

        def get(self, value: str) -> bytes:
            raise RuntimeError("fixture read failure")

        def resolve(self, value: str) -> object:
            raise AssertionError("resolve must not run after get failure")

        def close(self) -> None:
            return None

    _enable_fake_farchive(monkeypatch, SimpleNamespace(Farchive=FakeArchive))
    farchive_path = tmp_path / "source.farchive"
    farchive_path.write_bytes(b"fixture")

    run = branch_ops.project_he_branch_ops(
        farchive_path=str(farchive_path),
        data_dir=str(tmp_path),
        dry_run=True,
    )

    assert len(run.failures) == 1
    assert run.failures[0]["rule_id"] == "lawvm_fi_he_branch_farchive_read_failed"
    assert run.failures[0]["stage"] == "farchive_read"
    assert len(run.failure_witnesses) == 1
    assert run.failure_witnesses[0].detail == "RuntimeError: fixture read failure"


def test_tier2_state_failure_is_retained_by_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = branch_ops.HEBranchProjectionRun(
        farchive_path=str(tmp_path / "source.farchive"),
        data_dir=str(tmp_path),
        started_at="2026-01-01T00:00:00+00:00",
    )
    monkeypatch.setattr(branch_ops, "project_he_branch_ops", lambda **kwargs: run)

    import lawvm.tools.tier2_state as tier2_state

    def fail_write(**kwargs: object) -> None:
        raise OSError("fixture sidecar failure")

    monkeypatch.setattr(tier2_state, "write_projection_state_after_export", fail_write)
    args = SimpleNamespace(
        farchive=str(tmp_path / "source.farchive"),
        data_dir=str(tmp_path),
        limit=None,
        year_range=None,
        strict=False,
        verbose=False,
        dry_run=False,
    )

    branch_ops.main(args)

    assert len(run.failure_witnesses) == 1
    failure = run.failure_witnesses[0]
    assert failure.rule_id == "lawvm_fi_he_branch_tier2_state_failed"
    assert failure.stage == "tier2_state_write"
    assert "fixture sidecar failure" in failure.detail
    assert "lawvm_fi_he_branch_tier2_state_failed" in capsys.readouterr().err


def test_failure_witness_fields_are_bounded() -> None:
    failure = branch_ops.HEBranchProjectionFailure(
        locator="l" * 600,
        stage="s" * 200,
        detail="d" * 600,
        rule_id="r" * 200,
    )

    assert len(failure.locator) == 400
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.rule_id) == 120
