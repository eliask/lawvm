"""Collection-time checks for optional Swiss live-byte fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable


def _open_archive(path: Path):
    if not path.exists():
        return None
    try:
        from farchive import Farchive

        return Farchive(str(path), readonly=True)
    except (ImportError, OSError, ValueError):
        return None


def archive_has_manifest_artifacts(
    archive_path: Path,
    manifest_paths: Iterable[Path],
    *,
    artifact_roles: frozenset[str],
) -> bool:
    """Return true only when every selected manifest artifact has bytes."""

    archive = _open_archive(archive_path)
    if archive is None:
        return False
    found = False
    try:
        for manifest_path in manifest_paths:
            if not manifest_path.exists():
                return False
            try:
                lines = manifest_path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError):
                return False
            for line in lines:
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    return False
                if not isinstance(raw, dict):
                    return False
                role = raw.get("artifact_role")
                if role not in artifact_roles:
                    continue
                locator = raw.get("archive_locator")
                if not isinstance(locator, str) or not locator.strip():
                    return False
                found = True
                payload = archive.get(locator)
                if not isinstance(payload, bytes) or not payload:
                    return False
        return found
    finally:
        archive.close()


def archive_has_fixture_artifacts(archive_path: Path, fixture_path: Path) -> bool:
    """Return true only when every pinned fixture artifact has bytes."""

    archive = _open_archive(archive_path)
    if archive is None or not fixture_path.exists():
        return False
    try:
        try:
            raw = json.loads(fixture_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return False
        artifacts = raw.get("artifacts") if isinstance(raw, dict) else None
        if not isinstance(artifacts, list) or not artifacts:
            return False
        for artifact in artifacts:
            if not isinstance(artifact, dict):
                return False
            locator = artifact.get("archive_locator")
            if not isinstance(locator, str) or not locator.strip():
                return False
            payload = archive.get(locator)
            if not isinstance(payload, bytes) or not payload:
                return False
        return True
    finally:
        archive.close()


__all__ = ["archive_has_fixture_artifacts", "archive_has_manifest_artifacts"]
