from __future__ import annotations

import re
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1]


def test_getting_started_matches_declared_python_minimum() -> None:
    pyproject = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    getting_started = (_ROOT / "docs" / "getting-started.md").read_text(encoding="utf-8")

    metadata_match = re.search(r'^requires-python\s*=\s*">=(\d+\.\d+)"$', pyproject, re.MULTILINE)
    assert metadata_match is not None
    minimum = metadata_match.group(1)
    assert f"Python {minimum}+" in getting_started
    assert f"Python {minimum}" in getting_started


def test_new_zealand_public_status_mentions_actual_replay_boundary() -> None:
    jurisdictions = (_ROOT / "docs" / "jurisdictions.md").read_text(encoding="utf-8")

    assert "narrow actual-replay" in jurisdictions
    assert "lawvm nz-corpus replay-actual --work-id ID" in jurisdictions
    assert "lawvm bench -j nz" in jurisdictions
    assert "actual replay is deliberately blocked" not in jurisdictions


def test_viewer_public_wording_exposes_checker_level() -> None:
    viewer_readme = (_ROOT / "viewer" / "README.md").read_text(encoding="utf-8")
    viewer_i18n = (_ROOT / "viewer" / "statute-timeline.i18n.js").read_text(encoding="utf-8")

    assert "engine-verified transition" in viewer_readme
    assert "export's declared" in viewer_readme
    assert "There is no engine-verified checkpoint at the export's declared checker level" in viewer_i18n
    assert "There is no certified checkpoint" not in viewer_i18n
