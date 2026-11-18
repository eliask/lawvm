"""Fail-loud guard + single-resolver tests for corpus_store.

These cover the regression where a missing/stub corpus archive caused a
read-path open to silently create an empty ~61 KB SQLite stub (via Farchive's
writable constructor), which then masqueraded downstream as
"statute X not found in corpus". Read opens must now raise
CorpusArchiveMissingError and must never create a file on disk.
"""

import ast
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from lawvm.corpus_store import (
    CorpusArchiveMissingError,
    get_corpus_store,
    open_corpus_archive,
    resolve_farchive_path,
)

def _make_populated_archive(path: Path) -> None:
    """Create a Farchive whose size clears the 1 MB populated-corpus floor."""
    from farchive import Farchive

    archive = Farchive(path, readonly=False)
    try:
        archive.store(
            "finlex://sd/2002/738/fin/main.xml",
            os.urandom(2_000_000),  # high entropy: zstd cannot shrink below 1 MB
            storage_class="xml",
        )
    finally:
        archive.close()
    assert path.stat().st_size >= 1_000_000


def _make_stub_archive(path: Path) -> None:
    """Create an empty init_schema'd Farchive stub (~61 KB)."""
    from farchive import Farchive

    archive = Farchive(path, readonly=False)
    archive.close()
    assert path.stat().st_size < 1_000_000


@pytest.fixture(autouse=True)
def _clear_corpus_env(monkeypatch):
    """Isolate every test from ambient corpus-path env vars."""
    for var in ("LAWVM_FARCHIVE_DB", "LAWVM_CANONICAL_DATA_ROOT", "LAWVM_HE_FARCHIVE_DB"):
        monkeypatch.delenv(var, raising=False)


# ---------------------------------------------------------------------------
# (1) missing archive + read open raises, naming the path
# ---------------------------------------------------------------------------

def test_missing_archive_read_open_raises_naming_path(tmp_path, monkeypatch):
    missing = tmp_path / "nope.farchive"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(missing))

    with pytest.raises(CorpusArchiveMissingError) as exc:
        open_corpus_archive("finlex.farchive")

    msg = str(exc.value)
    assert "FARCHIVE_EMPTY_CORPUS" in msg
    assert str(missing) in msg
    assert "LAWVM_FARCHIVE_DB" in msg  # names the precedence rule
    assert "setup_worktree_links.sh" in msg  # remedy


def test_missing_archive_via_get_corpus_store_raises(tmp_path, monkeypatch):
    missing = tmp_path / "absent.farchive"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(missing))

    with pytest.raises(CorpusArchiveMissingError):
        get_corpus_store()


# ---------------------------------------------------------------------------
# (2) stub/empty archive raises the same error
# ---------------------------------------------------------------------------

def test_stub_archive_read_open_raises(tmp_path, monkeypatch):
    stub = tmp_path / "stub.farchive"
    _make_stub_archive(stub)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(stub))

    with pytest.raises(CorpusArchiveMissingError) as exc:
        open_corpus_archive("finlex.farchive")
    assert "FARCHIVE_EMPTY_CORPUS" in str(exc.value)


# ---------------------------------------------------------------------------
# (3) read open NEVER creates a file on disk
# ---------------------------------------------------------------------------

def test_read_open_never_creates_file(tmp_path, monkeypatch):
    missing = tmp_path / "should_not_exist.farchive"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(missing))

    with pytest.raises(CorpusArchiveMissingError):
        open_corpus_archive("finlex.farchive")

    assert not missing.exists()
    # No sidecar SQLite/WAL/lock files either.
    assert list(tmp_path.iterdir()) == []


def test_schema_read_access_error_is_not_reported_as_version_zero(tmp_path, monkeypatch):
    path = tmp_path / "populated.farchive"
    path.write_bytes(b"not an archive" * 100_000)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))

    with pytest.raises(sqlite3.DatabaseError) as caught:
        get_corpus_store()

    assert caught.value.sqlite_errorcode == sqlite3.SQLITE_NOTADB


def _legacy_wal_archive(path: Path) -> None:
    _make_populated_archive(path)
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    assert not path.with_name(path.name + "-wal").exists()
    assert not path.with_name(path.name + "-shm").exists()


def test_open_sidecar_free_legacy_wal_on_read_only_storage(tmp_path, monkeypatch):
    from lawvm.finland.finlex_html import fetch_html_oracle

    directory = tmp_path / "read-only"
    directory.mkdir()
    path = directory / "finlex.farchive"
    _legacy_wal_archive(path)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))
    before = set(directory.iterdir())
    path.chmod(0o444)
    directory.chmod(0o555)
    try:
        probe = directory / "probe"
        try:
            probe.touch()
        except PermissionError:
            pass
        else:
            probe.unlink()
            pytest.skip("process can write to a directory with write permissions removed")
        with pytest.raises(PermissionError), path.open("r+b"):
            pass
        # Verify this environment actually exposes the duplicate-open failure.
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            with pytest.raises(sqlite3.OperationalError):
                connection.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchone()

        archive, resolved, rule = open_corpus_archive("finlex.farchive")
        with archive:
            assert resolved == path
            assert "LAWVM_FARCHIVE_DB" in rule
            payload = archive.get("finlex://sd/2002/738/fin/main.xml")
            assert payload is not None
            assert len(payload) == 2_000_000
        assert fetch_html_oracle("2002", "738") is None
        assert set(directory.iterdir()) == before
    finally:
        directory.chmod(0o755)
        path.chmod(0o644)


def test_completed_statute_zip_import_is_readable_from_main_file_after_exit(tmp_path, monkeypatch):
    path = tmp_path / "legacy.farchive"
    _legacy_wal_archive(path)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))
    source = tmp_path / "statute.zip"
    entry = "akn/fi/act/statute/2099/1/fin@/main.xml"
    payload = b"<akomaNtoso><act/></akomaNtoso>"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(zipfile.ZipInfo(entry, (2026, 11, 18, 12, 30, 0)), payload)

    child = subprocess.run(
        [
            sys.executable, "-c",
            """
import os
import sys
from lawvm.corpus_store import open_corpus_archive
from lawvm.tools.import_zip import import_statute_zip

archive, _, _ = open_corpus_archive("finlex.farchive", writable=True)
report = import_statute_zip(sys.argv[1], archive)
assert report.total_imported == 1
print("Import returned", flush=True)
os._exit(0)
""",
            str(source),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert child.returncode == 0, child.stderr
    assert child.stdout.splitlines() == ["Import returned"]

    copy_dir = tmp_path / "independent"
    copy_dir.mkdir()
    copy = copy_dir / path.name
    shutil.copyfile(path, copy)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(copy))
    archive, _, _ = open_corpus_archive("finlex.farchive")
    locator = "finlex://sd/2099/1/fin/main.xml"
    with archive:
        assert archive.locators("finlex://sd/2099/%") == [locator]
        span = archive.resolve(locator)
        assert span is not None
        assert span.digest == hashlib.sha256(payload).hexdigest()
        assert archive.get(locator) == payload
        assert span.last_metadata == {
            "source_url": str(source),
            "source_surface": "statute-zip",
            "entry_name": entry,
            "zip_entry_mtime": "2026-11-18T12:30:00+00:00",
        }


def test_readable_incompatible_schema_keeps_farchive_version_refusal(tmp_path, monkeypatch):
    path = tmp_path / "old.farchive"
    connection = sqlite3.connect(path)
    try:
        connection.execute("CREATE TABLE schema_info (version INTEGER)")
        connection.execute("INSERT INTO schema_info VALUES (99)")
        connection.execute("CREATE TABLE padding (payload BLOB)")
        connection.execute("INSERT INTO padding VALUES (zeroblob(1100000))")
        connection.commit()
    finally:
        connection.close()
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))

    with pytest.raises(RuntimeError, match="schema version 99 is newer than supported version"):
        get_corpus_store()


@pytest.mark.parametrize("reader", ["slice", "pdf", "parallel", "parse", "census", "assessment"])
def test_pure_source_reader_never_creates_missing_archive(tmp_path, reader):
    missing = str(tmp_path / "missing.farchive")

    with pytest.raises(FileNotFoundError, match="missing[.]farchive"):
        if reader == "slice":
            from lawvm.finland.statute_ir_equivalence_slice import enumerate_slice_from_farchive

            enumerate_slice_from_farchive(missing)
        elif reader == "pdf":
            from lawvm.finland.source_document.pdf_profiles import load_manifestation_from_farchive

            load_manifestation_from_farchive("test://source", farchive_path=missing)
        elif reader == "parallel":
            from lawvm.tools.fi_parallel_witness import SOURCE_STATUTE, _read_text

            _read_text(missing, "test://source", source=SOURCE_STATUTE)
        elif reader == "parse":
            from lawvm.tools.fi_parse_corpus import enumerate_corpus

            enumerate_corpus(missing)
        elif reader == "census":
            from lawvm.tools.fi_statute_ir_census import assess_slice

            assess_slice(missing, members=((2018, 1121),))
        else:
            from lawvm.finland.statute_disposition_adapter import run_from_farchive

            run_from_farchive(
                farchive_path=missing,
                pdf_locator="test://source.pdf",
                xml_locator="test://source.xml",
                year=2018,
                number=1121,
            )

    assert list(tmp_path.iterdir()) == []


def test_readonly_source_readers_preserve_existing_source_bytes(tmp_path):
    from farchive import Farchive
    from lawvm.finland.source_document.pdf_profiles import load_manifestation_from_farchive
    from lawvm.finland.statute_ir_equivalence_slice import enumerate_slice_from_farchive
    from lawvm.tools.fi_parallel_witness import SOURCE_STATUTE, _read_text
    from lawvm.tools.fi_parse_corpus import enumerate_corpus

    path = tmp_path / "source.farchive"
    locator = "finlex://sd/2018/1121/fin/main.xml"
    source = b"<statute><p>source text</p></statute>"
    with Farchive(path) as archive:
        archive.store(locator, source)
    assert _read_text(str(path), locator, source=SOURCE_STATUTE) == "source text"
    assert load_manifestation_from_farchive(locator, farchive_path=str(path)).source_bytes == source
    assert enumerate_slice_from_farchive(str(path)) == ()
    assert enumerate_corpus(str(path)) == []


# ---------------------------------------------------------------------------
# (4) LAWVM_CANONICAL_DATA_ROOT override resolves correctly
# ---------------------------------------------------------------------------

def test_canonical_data_root_resolution(tmp_path, monkeypatch):
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    path, rule = resolve_farchive_path("finlex.farchive")
    assert path == tmp_path / "data" / "finlex.farchive"
    assert "LAWVM_CANONICAL_DATA_ROOT" in rule


def test_canonical_data_root_open_succeeds_when_populated(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    archive_path = data_dir / "finlex.farchive"
    _make_populated_archive(archive_path)

    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path))
    archive, resolved, rule = open_corpus_archive("finlex.farchive")
    try:
        assert resolved == archive_path
        assert "LAWVM_CANONICAL_DATA_ROOT" in rule
        assert archive.get("finlex://sd/2002/738/fin/main.xml") is not None
    finally:
        archive.close()


def test_explicit_env_precedence_over_canonical_root(tmp_path, monkeypatch):
    explicit = tmp_path / "explicit.farchive"
    _make_populated_archive(explicit)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(explicit))
    monkeypatch.setenv("LAWVM_CANONICAL_DATA_ROOT", str(tmp_path / "other"))

    path, rule = resolve_farchive_path("finlex.farchive")
    assert path == explicit
    assert "LAWVM_FARCHIVE_DB" in rule


def test_he_resolver_uses_distinct_env_var(tmp_path, monkeypatch):
    he_explicit = tmp_path / "he.farchive"
    monkeypatch.setenv("LAWVM_HE_FARCHIVE_DB", str(he_explicit))
    # The finlex var must NOT leak into HE resolution.
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(tmp_path / "finlex.farchive"))

    path, rule = resolve_farchive_path(
        "fi_government_proposal.farchive", explicit_env="LAWVM_HE_FARCHIVE_DB"
    )
    assert path == he_explicit
    assert "LAWVM_HE_FARCHIVE_DB" in rule


# ---------------------------------------------------------------------------
# (5) explicit create flag still creates for ingest paths
# ---------------------------------------------------------------------------

def test_allow_create_creates_missing_archive(tmp_path, monkeypatch):
    target = tmp_path / "fresh_ingest.farchive"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(target))
    assert not target.exists()

    archive, resolved, _rule = open_corpus_archive("finlex.farchive", allow_create=True)
    try:
        assert resolved == target
        assert target.exists()  # ingest legitimately creates
        archive.store("finlex://sd/2002/738/fin/main.xml", b"<xml/>", storage_class="xml")
    finally:
        archive.close()


def test_allow_create_rejects_extensionless_archive_path(tmp_path, monkeypatch):
    target = tmp_path / "unused"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(target))

    with pytest.raises(ValueError, match="extensionless farchive destination"):
        open_corpus_archive("finlex.farchive", allow_create=True)

    assert not target.exists()


def test_writable_open_on_populated_does_not_recreate(tmp_path, monkeypatch):
    archive_path = tmp_path / "rw.farchive"
    _make_populated_archive(archive_path)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(archive_path))

    archive, _resolved, _rule = open_corpus_archive("finlex.farchive", writable=True)
    try:
        archive.store("finlex://sd/2099/1/fin/main.xml", b"<new/>", storage_class="xml")
        assert archive.get("finlex://sd/2099/1/fin/main.xml") == b"<new/>"
    finally:
        archive.close()


def test_writable_open_on_missing_still_fails_loud(tmp_path, monkeypatch):
    missing = tmp_path / "missing_rw.farchive"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(missing))

    with pytest.raises(CorpusArchiveMissingError):
        open_corpus_archive("finlex.farchive", writable=True)
    assert not missing.exists()


def test_source_tree_does_not_open_default_archive_writable():
    root = Path(__file__).resolve().parents[1] / "src" / "lawvm"
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        source = path.read_text()
        if "Farchive" not in source or "_archive_path" not in source:
            continue
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Name) or node.func.id != "Farchive":
                continue
            if not node.args:
                continue
            first_arg = node.args[0]
            if (
                not isinstance(first_arg, ast.Call)
                or not isinstance(first_arg.func, ast.Name)
                or first_arg.func.id != "_archive_path"
            ):
                continue
            readonly_kw = next(
                (keyword for keyword in node.keywords if keyword.arg == "readonly"),
                None,
            )
            if (
                readonly_kw is None
                or not isinstance(readonly_kw.value, ast.Constant)
                or readonly_kw.value.value is not True
            ):
                rel = path.relative_to(root.parents[1])
                offenders.append(f"{rel}:{node.lineno}")

    assert offenders == []
