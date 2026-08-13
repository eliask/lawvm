"""Strict JSON-boundary tests for UK legal-state coordinate manifests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from lawvm.uk_legislation.state_coordinate import (
    UKCoordinateDimension,
    UKCoordinateDimensionName,
    UKCoordinateDimensionStatus,
    UKEffectCheckpoint,
    UKEffectCheckpointKind,
    UKKeeperManifestation,
    UKKeeperManifestationKind,
    UKLegalStateCoordinate,
)
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.uk_divergence_account import (
    UKDivergenceSourceStatus,
    UKDivergenceSourceWitness,
    build_uk_divergence_account_for_snapshots,
)
from lawvm.tools.uk_coordinate_manifest import (
    UK_COORDINATE_MANIFEST_SCHEMA,
    UKCoordinateManifest,
    UKCoordinateManifestEntry,
    UKCoordinateManifestError,
    load_uk_coordinate_manifest,
)


def _coordinate(statute_id: str = "ukpga/test/1") -> UKLegalStateCoordinate:
    def resolved(name: UKCoordinateDimensionName, value: str) -> UKCoordinateDimension:
        return UKCoordinateDimension(
            name=name,
            status=UKCoordinateDimensionStatus.RESOLVED,
            value=value,
            evidence_refs=(f"test:{name.value}",),
        )

    def not_applicable(name: UKCoordinateDimensionName) -> UKCoordinateDimension:
        return UKCoordinateDimension(
            name=name,
            status=UKCoordinateDimensionStatus.NOT_APPLICABLE,
            evidence_refs=(f"test:{name.value}",),
        )

    return UKLegalStateCoordinate(
        statute_id=statute_id,
        legal_as_of=resolved(UKCoordinateDimensionName.LEGAL_AS_OF, "2026-01-01"),
        extent=resolved(UKCoordinateDimensionName.EXTENT, "E+W"),
        application=not_applicable(UKCoordinateDimensionName.APPLICATION),
        purpose=not_applicable(UKCoordinateDimensionName.PURPOSE),
        savings=not_applicable(UKCoordinateDimensionName.SAVINGS),
        expiry=not_applicable(UKCoordinateDimensionName.EXPIRY),
        prospective=not_applicable(UKCoordinateDimensionName.PROSPECTIVE),
        source_cutoff=resolved(UKCoordinateDimensionName.SOURCE_CUTOFF, "2026-02-01"),
        effect_checkpoint=UKEffectCheckpoint(
            kind=UKEffectCheckpointKind.APPLIED_ONLY,
            account_root="a" * 64,
            source_cutoff="2026-02-01",
            included_effect_ids=("effect-1",),
        ),
        keeper_manifestation=UKKeeperManifestation(
            kind=UKKeeperManifestationKind.POINT_IN_TIME,
            locator="https://example.test/ukpga/test/1/2026-01-01/data.xml",
            digest="b" * 64,
            legal_as_of="2026-01-01",
            effect_checkpoint=UKEffectCheckpointKind.APPLIED_ONLY,
            outstanding_unapplied_effects=False,
            source_status="available",
        ),
    )


def _write_manifest(path: Path, coordinate: UKLegalStateCoordinate) -> None:
    payload = {
        "schema": UK_COORDINATE_MANIFEST_SCHEMA,
        "entries": [
            {
                "statute_id": coordinate.statute_id,
                "replay_coordinate": coordinate.to_dict(),
                "oracle_coordinate": coordinate.to_dict(),
            }
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_manifest_round_trip_preserves_canonical_coordinate(tmp_path: Path) -> None:
    path = tmp_path / "coordinates.json"
    original = _coordinate()
    _write_manifest(path, original)

    loaded = load_uk_coordinate_manifest(path)
    entry = loaded.for_statute(original.statute_id)

    assert entry.replay_coordinate.coordinate_digest == original.coordinate_digest
    assert entry.oracle_coordinate.to_dict() == original.to_dict()


def test_manifest_entry_rejects_untyped_identity_or_coordinates() -> None:
    coordinate = _coordinate()
    with pytest.raises(TypeError, match="statute_id must be text"):
        UKCoordinateManifestEntry(
            statute_id=cast(Any, 17),
            replay_coordinate=coordinate,
            oracle_coordinate=coordinate,
        )
    with pytest.raises(TypeError, match="replay_coordinate"):
        UKCoordinateManifestEntry(
            statute_id=coordinate.statute_id,
            replay_coordinate=cast(Any, coordinate.to_dict()),
            oracle_coordinate=coordinate,
        )


def test_manifest_rejects_untyped_entries_and_lookup_ids() -> None:
    with pytest.raises(TypeError, match="entries must be"):
        UKCoordinateManifest((cast(Any, "not-an-entry"),))
    manifest = UKCoordinateManifest(
        (
            UKCoordinateManifestEntry(
                statute_id="ukpga/test/1",
                replay_coordinate=_coordinate(),
                oracle_coordinate=_coordinate(),
            ),
        )
    )
    with pytest.raises(UKCoordinateManifestError, match="lookup requires"):
        manifest.for_statute(cast(Any, 42))


def test_manifest_rejects_digest_tampering(tmp_path: Path) -> None:
    path = tmp_path / "coordinates.json"
    coordinate = _coordinate()
    _write_manifest(path, coordinate)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["entries"][0]["replay_coordinate"]["coordinate_digest"] = "0" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(UKCoordinateManifestError, match="coordinate_digest"):
        load_uk_coordinate_manifest(path)


def test_manifest_rejects_missing_statute_entry(tmp_path: Path) -> None:
    path = tmp_path / "coordinates.json"
    _write_manifest(path, _coordinate())

    loaded = load_uk_coordinate_manifest(path)
    with pytest.raises(UKCoordinateManifestError, match="missing coordinate entry"):
        loaded.for_statute("ukpga/missing/9")


def test_manifest_rejects_unknown_schema(tmp_path: Path) -> None:
    path = tmp_path / "coordinates.json"
    _write_manifest(path, _coordinate())
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema"] = "lawvm.unknown.v1"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(UKCoordinateManifestError, match="expected"):
        load_uk_coordinate_manifest(path)


def test_manifest_rejects_reordered_dimensions(tmp_path: Path) -> None:
    path = tmp_path / "coordinates.json"
    _write_manifest(path, _coordinate())
    payload = json.loads(path.read_text(encoding="utf-8"))
    dimensions = payload["entries"][0]["replay_coordinate"]["dimensions"]
    dimensions[0], dimensions[1] = dimensions[1], dimensions[0]
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(UKCoordinateManifestError, match="canonical legal-state order"):
        load_uk_coordinate_manifest(path)


def test_baseline_cli_rejects_malformed_manifest_before_replay(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import scripts.uk_source_first_causal_baseline as baseline

    path = tmp_path / "coordinates.json"
    path.write_text("{not-json", encoding="utf-8")

    result = baseline.main(
        [
            "--ids",
            "ukpga/test/1",
            "--db",
            str(tmp_path / "missing.farchive"),
            "--coordinate-manifest",
            str(path),
        ]
    )

    assert result == 2
    assert "coordinate-manifest-error" in capsys.readouterr().err


def test_source_first_collector_forwards_both_typed_coordinates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import scripts.uk_source_first_causal_baseline as baseline

    statute_id = "ukpga/test/1"
    coordinate = _coordinate(statute_id)
    manifest = UKCoordinateManifest(
        (
            UKCoordinateManifestEntry(
                statute_id=statute_id,
                replay_coordinate=coordinate,
                oracle_coordinate=coordinate,
            ),
        )
    )
    statute = IRStatute(
        statute_id=statute_id,
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),),
        ),
    )
    source = UKDivergenceSourceWitness(
        statute_id=statute_id,
        status=UKDivergenceSourceStatus.PARSED_NONEMPTY,
        locator="source:test",
    )
    account = build_uk_divergence_account_for_snapshots(
        statute,
        statute,
        source=source,
        effect_account=None,
        commensurability=None,
    )
    archive = tmp_path / "uk.farchive"
    archive.write_bytes(b"fixture")
    calls: list[dict[str, object]] = []

    def fake_dump(statute_id: str, **kwargs: object) -> str:
        calls.append({"statute_id": statute_id, **kwargs})
        sink = cast(list[object], kwargs["divergence_account_out"])
        sink.append(account)
        return "review"

    monkeypatch.setattr(baseline, "dump_uk_statute", fake_dump)
    run = baseline.collect_source_first_baseline(
        (statute_id,), db_path=archive, coordinate_manifest=manifest
    )

    assert run.entries[0].status.value == "accounted"
    assert calls[0]["replay_coordinate"] is coordinate
    assert calls[0]["oracle_coordinate"] is coordinate
