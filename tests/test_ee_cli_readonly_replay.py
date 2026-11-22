"""Exercise EE diagnostics with private archives and no live RT transport."""

import json
import os
from pathlib import Path
import subprocess
import sys

from farchive import Farchive
import pytest


_ACT_ID = "101012024001"
_ORACLE_ID = "101012024002"
_RT_ACT_URL = "https://www.riigiteataja.ee/akt/{}.xml"
_ACT_XML = b"""\
<oigusakt xmlns="akt_1_10.06.2010">
  <metaandmed><kehtivuseAlgus>2024-01-01</kehtivuseAlgus></metaandmed>
  <aktinimi><nimi><pealkiri>Test Act</pealkiri></nimi></aktinimi>
  <sisu><paragrahv><paragrahvNr>1</paragrahvNr>
    <sisuTekst><tavatekst>Test provision.</tavatekst></sisuTekst>
  </paragrahv></sisu>
</oigusakt>
"""


@pytest.fixture
def archive_path(tmp_path: Path) -> Path:
    # Supply the ordinary archive path without touching the repository's data.
    src = tmp_path / "src"
    src.symlink_to(Path(__file__).resolve().parents[1] / "src", target_is_directory=True)
    data = tmp_path / "data"
    data.mkdir()
    return data / "ee_riigiteataja.farchive"


def _run_cli(tmp_path: Path, command: str, oracle_id: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "lawvm.tools.cli", command, "-j", "ee", _ACT_ID,
         "--oracle-id", oracle_id, "--json"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src"), "PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.skipif(os.name != "posix", reason="Farchive writer locks are POSIX-only")
@pytest.mark.parametrize("command", ["ops", "explain"])
def test_ee_cli_replays_with_writer_lock_unavailable(
    tmp_path: Path, archive_path: Path, command: str,
) -> None:
    with Farchive(archive_path) as archive:
        archive.store(_RT_ACT_URL.format(_ACT_ID), _ACT_XML)

    # Make a writable open fail even if the test process can ignore file mode bits.
    lock_path = archive_path.with_suffix(".farchive.writer.lock")
    lock_path.unlink()
    lock_path.mkdir()
    run = _run_cli(tmp_path, command, _ACT_ID)

    assert run.returncode == 0, run.stderr
    payload = json.loads(run.stdout)
    assert (payload["base_id"], payload["oracle_id"], payload["as_of"]) == (
        _ACT_ID, _ACT_ID, "2024-01-01",
    )
    if command == "ops":
        assert payload["ops"] == []
    else:
        assert payload["divergences"] == []


@pytest.mark.skipif(os.name != "posix", reason="Stub curl uses a POSIX executable script")
@pytest.mark.parametrize("command", ["ops", "explain"])
def test_ee_cli_caches_fetched_base(
    tmp_path: Path, archive_path: Path, command: str,
) -> None:
    # Resolve the cutoff from a cached oracle, then fetch the missing base in replay.
    base_url = _RT_ACT_URL.format(_ACT_ID)
    with Farchive(archive_path) as archive:
        archive.store(_RT_ACT_URL.format(_ORACLE_ID), _ACT_XML)

    curl = tmp_path / "curl"
    curl.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"assert sys.argv[-1] == {base_url!r}, sys.argv[-1]\n"
        f"Path(sys.argv[sys.argv.index('-o') + 1]).write_bytes({_ACT_XML!r})\n"
        "Path('curl-served').touch()\n",
        encoding="utf-8",
    )
    curl.chmod(0o700)

    run = _run_cli(tmp_path, command, _ORACLE_ID)
    with Farchive(archive_path, readonly=True) as archive:
        cached = archive.get(base_url)
    assert (tmp_path / "curl-served").exists(), (run.stdout, run.stderr)
    assert (run.returncode, cached) == (0, _ACT_XML), (run.stdout, run.stderr)
    payload = json.loads(run.stdout)
    assert (payload["base_id"], payload["oracle_id"], payload["as_of"]) == (
        _ACT_ID, _ORACLE_ID, "2024-01-01",
    )
