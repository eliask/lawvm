"""Ratchets for the LawVM-owned HE full-operation claim sidecar."""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest

from lawvm.finland.he_operation_claim_overlay import OperationClaimOverlayInvariantError
from lawvm.tools.cli import main as cli_main

_SEC = "§"
_BODY = "Viidennen pykalan uusi teksti riittavan pitkana vertailua varten."


def _inputs(tmp_path: Path) -> tuple[Path, Path]:
    clause = f"Eduskunnan paatoksen mukaisesti muutetaan testilain (123/2020) 5 {_SEC} seuraavasti:"
    xml = (
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        '<act><mainBody><hcontainer name="bills"><hcontainer name="bill" eId="bill_1">'
        f'<hcontainer name="enactingClause"><p>{clause}</p></hcontainer>'
        '<hcontainer name="statuteProvisionsWrapper">'
        f'<section eId="bill_1__sec_5"><p>5 {_SEC} {_BODY}</p></section>'
        '</hcontainer></hcontainer></hcontainer></mainBody></act></akomaNtoso>'
    )
    reading = f"Laki testilain muuttamisesta\n{clause}\n5 {_SEC} {_BODY}\n"
    xml_path = tmp_path / "he.xml"
    reading_path = tmp_path / "he.txt"
    xml_path.write_text(xml, encoding="utf-8")
    reading_path.write_text(reading, encoding="utf-8")
    return xml_path, reading_path


def test_cli_emits_overlay_separately_from_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    xml_path, reading_path = _inputs(tmp_path)
    overlay_path = tmp_path / "overlay.json"
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "fi-he-assessment-bundle", "--xml", str(xml_path),
        "--reading-text", str(reading_path), "--he-year", "2020", "--he-number", "1",
        "--overlay-out", str(overlay_path), "--json",
    ])
    cli_main()
    wire = json.loads(capsys.readouterr().out)
    overlay = json.loads(overlay_path.read_text(encoding="utf-8"))
    assert "claims" not in wire
    assert overlay["claim_count"] == 1
    assert overlay["claims"][0]["effect_execution_authorization"] is False
    assert _BODY not in overlay_path.read_text(encoding="utf-8")


def test_operation_claim_cannot_be_relabelled_as_replay_authority(tmp_path: Path) -> None:
    xml_path, reading_path = _inputs(tmp_path)
    from lawvm.tools.fi_he_assessment_bundle import run

    report = run(
        xml_path=xml_path, reading_text_path=reading_path,
        he_year=2020, he_number=1, he_id=None,
    )
    (claim,) = report.operation_claims
    with pytest.raises(OperationClaimOverlayInvariantError, match="cannot authorize replay"):
        dataclasses.replace(claim, effect_execution_authorization=True)
