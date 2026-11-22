"""Exercise EE diagnostics without pytest's RT adapter initialization."""

import json
import os
from pathlib import Path
import subprocess
import sys

from farchive import Farchive
import pytest


_ACT_ID = "101012024001"
_ACT_XML = b"""\
<oigusakt xmlns="akt_1_10.06.2010">
  <metaandmed><kehtivuseAlgus>2024-01-01</kehtivuseAlgus></metaandmed>
  <aktinimi><nimi><pealkiri>Test Act</pealkiri></nimi></aktinimi>
  <sisu><paragrahv><paragrahvNr>1</paragrahvNr>
    <sisuTekst><tavatekst>Test provision.</tavatekst></sisuTekst>
  </paragrahv></sisu>
</oigusakt>
"""


@pytest.mark.skipif(os.name != "posix", reason="Farchive writer locks are POSIX-only")
@pytest.mark.parametrize("command", ["ops", "explain"])
def test_ee_cli_replays_with_writer_lock_unavailable(tmp_path: Path, command: str) -> None:
    # Supply the ordinary archive path without touching the repository's data.
    src = tmp_path / "src"
    src.symlink_to(Path(__file__).resolve().parents[1] / "src", target_is_directory=True)
    data = tmp_path / "data"
    data.mkdir()
    db_path = data / "ee_riigiteataja.farchive"
    with Farchive(db_path) as archive:
        archive.store(f"https://www.riigiteataja.ee/akt/{_ACT_ID}.xml", _ACT_XML)

    # Make a writable open fail even if the test process can ignore file mode bits.
    lock_path = data / "ee_riigiteataja.farchive.writer.lock"
    lock_path.unlink()
    lock_path.mkdir()
    run = subprocess.run(
        [sys.executable, "-m", "lawvm.tools.cli", command, "-j", "ee", _ACT_ID,
         "--oracle-id", _ACT_ID, "--json"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(src), "PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert run.returncode == 0, run.stderr
    payload = json.loads(run.stdout)
    assert (payload["base_id"], payload["oracle_id"], payload["as_of"]) == (
        _ACT_ID, _ACT_ID, "2024-01-01",
    )
    if command == "ops":
        assert payload["ops"] == []
    else:
        assert payload["divergences"] == []
