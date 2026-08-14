"""Production-path tests for the House source-partition census."""

from __future__ import annotations

import json
from dataclasses import dataclass
from argparse import Namespace

import pytest

from lawvm.japan import cli as japan_cli
from lawvm.japan.house_census import build_japan_house_partition_census


@dataclass
class _Archive:
    values: dict[str, bytes | None]

    def locators(self, pattern: str = "%") -> list[str]:
        del pattern
        return list(self.values)

    def get(self, locator: str) -> bytes | None:
        return self.values.get(locator)


def _locator(name: str) -> str:
    return f"jp://source/house/act/{name}/text.html"


def _html(text: str) -> bytes:
    return text.encode("utf-8")


def test_house_partition_census_accounts_complete_manifests() -> None:
    archive = _Archive(
        {
            _locator("a"): (
                _html(
                    '<html><head><style>.x{display:none}</style></head>'
                    '<body><p>第一条</p><p>表 &amp; 本文</p></body></html>'
                )
            ),
            _locator("b"): _html("<html><body><p>第二条</p></body></html>"),
        }
    )

    census = build_japan_house_partition_census(archive)

    assert census.scanned_manifest_count == 2
    assert census.parsed_manifest_count == 2
    assert census.missing_manifest_count == 0
    assert census.parse_failure_count == 0
    assert census.exact_byte_map_count == 2
    assert census.inexact_byte_map_count == 0
    assert census.complete_partition_count == 2
    assert census.complete_ledger_count == 2
    assert census.total_visible_chars == census.total_owned_visible_chars
    assert census.total_ignored_chars > 0
    assert census.accounting_complete
    assert census.complete
    assert len(census.artifact_digests) == 2
    assert census.as_dict()["complete"] is True
    assert census.as_dict()["accounting_complete"] is True


def test_house_partition_census_scope_cap_is_not_complete() -> None:
    archive = _Archive(
        {
            _locator("a"): _html("<html><body><p>第一条</p></body></html>"),
            _locator("b"): _html("<html><body><p>第二条</p></body></html>"),
        }
    )

    census = build_japan_house_partition_census(archive, max_manifests=1)

    assert census.scanned_manifest_count == 1
    assert census.omitted_manifest_count == 1
    assert census.complete is False


def test_house_partition_census_retains_missing_and_inexact_lanes() -> None:
    archive = _Archive(
        {
            _locator("bad"): b'<html><body><p>\xff</p></body></html>',
            _locator("missing"): None,
        }
    )

    census = build_japan_house_partition_census(archive)
    kinds = {item.kind for item in census.residuals}

    assert census.missing_manifest_count == 1
    assert census.parsed_manifest_count == 1
    assert census.inexact_byte_map_count == 1
    assert "japan_house_census_source_missing" in kinds
    assert "japan_house_decode_unresolved" in kinds
    assert "japan_house_census_byte_map_inexact" in kinds
    assert census.complete is False


def test_house_partition_census_rejects_non_positive_scope() -> None:
    with pytest.raises(ValueError, match="max_manifests"):
        build_japan_house_partition_census(_Archive({}), max_manifests=0)


def test_house_partition_census_cli_strict_gate_is_live(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    locator = _locator("missing")
    archive = _Archive({locator: None})

    class ReadOnlyArchive(_Archive):
        def close(self) -> None:
            return None

    monkeypatch.setattr(
        japan_cli,
        "open_japan_farchive",
        lambda *_args, **_kwargs: ReadOnlyArchive(archive.values),
    )
    output = tmp_path / "house-partition.json"

    with pytest.raises(SystemExit, match="1"):
        japan_cli.main(
            Namespace(
                japan_command="house-partition-census",
                dest=None,
                max_manifests=None,
                strict=True,
                out=str(output),
            )
        )

    payload = json.loads(capsys.readouterr().out)
    assert payload["strict_profile"] == "japan.strict.v1"
    assert payload["strict_blocked"] is True
    assert payload["complete"] is False
    assert any(
        item["kind"] == "japan_house_census_source_missing"
        for item in payload["residuals"]
    )
    assert json.loads(output.read_text(encoding="utf-8"))["strict_blocked"] is True
