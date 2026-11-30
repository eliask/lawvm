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
_ORACLE_XML = _ACT_XML.replace(b"2024-01-01", b"2024-02-01").replace(b"Test Act", b"Test Oracle")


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


def _stub_curl(tmp_path: Path, url: str, response: bytes) -> Path:
    curl = tmp_path / "curl"
    calls = tmp_path / "curl-calls"
    curl.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        "with Path('curl-calls').open('a') as log:\n"
        "    print(sys.argv[-1], file=log)\n"
        f"assert sys.argv[-1] == {url!r}, sys.argv[-1]\n"
        f"Path(sys.argv[sys.argv.index('-o') + 1]).write_bytes({response!r})\n",
        encoding="utf-8",
    )
    curl.chmod(0o700)
    return calls


@pytest.mark.parametrize(
    "route", ["unified", "module", "preloaded-module", "direct", "preloaded-direct"],
)
def test_spec_ledger_installs_source_reader_for_the_archived_pair(
    tmp_path: Path, archive_path: Path, route: str,
) -> None:
    with Farchive(archive_path) as archive:
        archive.store(_RT_ACT_URL.format(_ACT_ID), _ACT_XML)
        archive.store(_RT_ACT_URL.format(_ORACLE_ID), _ORACLE_XML)
    pair = f"{_ACT_ID}/{_ORACLE_ID}"
    if route in {"direct", "preloaded-direct"}:
        preloaded = "import lawvm.estonia.spec_ledger_adapter\n" if route == "preloaded-direct" else ""
        script = preloaded + f"""
import json
import sys
from pathlib import Path
from lawvm.spec_ledger import get_ledger_adapter, run_ledger
from lawvm.semantic.spec_ledger import SpecLedger
bridge = "lawvm.estonia.acquisition.spec_ledger_bridge"
assert bridge not in sys.modules
adapter = get_ledger_adapter("ee")
assert adapter.jurisdiction == "ee" and bridge in sys.modules
ledger = run_ledger("ee", [{pair!r}], "official_consolidation")
assert isinstance(ledger, SpecLedger)
Path("ledger.json").write_text(json.dumps(ledger.to_dict()))
"""
        entry = ["-c", script]
    else:
        cli_entries = {
            "unified": ["-m", "lawvm.tools.cli", "spec-ledger"],
            "module": ["-m", "lawvm.tools.spec_ledger"],
            "preloaded-module": [
                "-c",
                "import lawvm.estonia.spec_ledger_adapter; "
                "from lawvm.tools.spec_ledger import main; raise SystemExit(main())",
            ],
        }
        entry = [*cli_entries[route], "-j", "ee", pair, "--json", "ledger.json"]
    run = subprocess.run(
        [sys.executable, *entry],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src"), "PATH": str(tmp_path)},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert run.returncode == 0, run.stderr
    report = json.loads((tmp_path / "ledger.json").read_text())
    assert (report["jurisdiction"], report["statutes"], report["statute_errors"]) == ("ee", 1, 0)


def test_unified_spec_ledger_uses_the_registered_adapter(tmp_path: Path, archive_path: Path) -> None:
    script = """
import sys
from dataclasses import replace
from lawvm.estonia.spec_ledger_adapter import EE_LEDGER_ADAPTER
from lawvm.spec_ledger import StatuteLedgerInput, get_ledger_adapter, register_ledger_adapter
from lawvm.tools.cli import main

def injected_inputs(sids, mode):
    yield StatuteLedgerInput(sid=sids[0], rule_firings={"injected": 2}, divergences=[])

injected = replace(EE_LEDGER_ADAPTER, ledger_inputs=injected_inputs)
register_ledger_adapter(injected)
assert get_ledger_adapter("ee") is injected
assert "lawvm.estonia.acquisition.spec_ledger_bridge" not in sys.modules
sys.argv = ["lawvm", "spec-ledger", "-j", "ee", "100/200", "--json", "ledger.json"]
main()
"""
    run = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src"), "PATH": str(tmp_path)},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert run.returncode == 0, run.stderr
    report = json.loads((tmp_path / "ledger.json").read_text())
    assert [(row["rule_id"], row["firings"]) for row in report["rules"]] == [("injected", 2)]


@pytest.mark.skipif(os.name != "posix", reason="Stub curl uses a POSIX executable script")
@pytest.mark.parametrize("command", ["ops", "explain"])
@pytest.mark.parametrize("missing_id", [_ACT_ID, _ORACLE_ID], ids=["base", "oracle"])
def test_ee_cli_caches_fetched_act(
    tmp_path: Path, archive_path: Path, command: str, missing_id: str,
) -> None:
    missing_url = _RT_ACT_URL.format(missing_id)
    response = _ACT_XML if missing_id == _ACT_ID else _ORACLE_XML
    with Farchive(archive_path) as archive:
        if missing_id == _ACT_ID:
            archive.store(_RT_ACT_URL.format(_ORACLE_ID), _ORACLE_XML)
        else:
            archive.store(_RT_ACT_URL.format(_ACT_ID), _ACT_XML)
        assert archive.get(missing_url) is None

    calls = _stub_curl(tmp_path, missing_url, response)
    cold = _run_cli(tmp_path, command, _ORACLE_ID)
    assert calls.read_text().splitlines() == [missing_url], (cold.stdout, cold.stderr)
    assert cold.returncode == 0, cold.stderr
    payload = json.loads(cold.stdout)
    assert (payload["base_id"], payload["oracle_id"], payload["as_of"]) == (
        _ACT_ID, _ORACLE_ID, "2024-02-01",
    )
    if command == "explain":
        assert payload["oracle_title"] == "Test Oracle"
    with Farchive(archive_path, readonly=True) as archive:
        assert archive.get(missing_url) == response

    warm = _run_cli(tmp_path, command, _ORACLE_ID)
    assert warm.returncode == 0, warm.stderr
    assert json.loads(warm.stdout) == payload
    assert calls.read_text().splitlines() == [missing_url]
