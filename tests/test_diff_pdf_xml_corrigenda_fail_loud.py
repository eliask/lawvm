"""§1.10 guard-liveness tests for ``scripts/diff_pdf_xml_corrigenda.py``.

The script's ``_pdf_bytes_to_text`` previously used the
``NamedTemporaryFile(suffix=".pdf", delete=False)`` + manual
``Path(tmp_path).unlink(missing_ok=True)`` pattern with a bare
``except Exception: return None`` (silent swallow). C4 migrated the tempfile to
``tempfile.TemporaryDirectory`` (so the context manager handles cleanup on
every exit path) and routed the unexpected-exception swallow through
``named_swallow`` so a typed Finding surfaces via ``log_emitter``.

Mirrors the corrigendum.py ``_pdf_page_count`` migration precedent at iter2 W6
LOW-1 (``test_pdf_page_count_cleans_up_tempfile_on_subprocess_timeout_expired``
in ``test_corrigendum_fail_loud.py``) and the sweden/grafter.py
``se_pdf_bytes_to_text`` named_swallow precedent
(``test_sweden_grafter_pdf_bytes_to_text_witnesses_unexpected_subprocess_error``).
"""
import logging
import subprocess
import tempfile
from pathlib import Path

import pytest

import scripts.diff_pdf_xml_corrigenda as dpzc  # noqa: F401  (asserts importability)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TrackingTempDir(dpzc.tempfile.TemporaryDirectory):
    """Subclass that records the tempdir paths it creates so the test can
    assert they were unlinked by ``__exit__`` even on exception."""

    _seen: list[str] = []

    def __enter__(self) -> str:
        ret = super().__enter__()
        _TrackingTempDir._seen.append(self.name)
        return ret


def _tracking_tempdir_confined_to(root: Path) -> type[_TrackingTempDir]:
    """A ``_TrackingTempDir`` that creates its directory under *root*.

    Production passes no ``dir=``, so every directory the invocation under test
    creates lands in *root* and the leak assertion below reads exactly the
    entries this invocation could have left behind. An invocation that chooses
    its own ``dir=`` keeps it, and the ownership assertion in each test fails.
    """

    class _ConfinedTrackingTempDir(_TrackingTempDir):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("dir", str(root))
            super().__init__(*args, **kwargs)

    return _ConfinedTrackingTempDir


def _assert_no_orphaned_diff_pdf_tempdirs(root: Path) -> None:
    """Assert no ``diff_pdf_xml_corrigenda_*`` entry is left under *root*.

    *root* is the scratch directory this test owns (see
    ``_tracking_tempdir_confined_to``). The shared system temp root also holds
    other tests' and workers' matching directories, which this invocation did
    not create.
    """
    leftover: list[Path] = sorted(root.glob("diff_pdf_xml_corrigenda_*"))
    assert not leftover, (
        f"orphaned diff_pdf_xml_corrigenda_* tempdirs under {root} "
        f"(TemporaryDirectory leak): {leftover}"
    )


# ---------------------------------------------------------------------------
# Test 1: TemporaryDirectory cleans up on subprocess TimeoutExpired
# ---------------------------------------------------------------------------

def test_pdf_bytes_to_text_cleans_up_tempfile_on_subprocess_timeout_expired(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    """``_pdf_bytes_to_text`` cleans up its tempfile on ``subprocess.TimeoutExpired``.

    Regression for C4: the prior ``NamedTemporaryFile(suffix=".pdf", delete=False)``
    + in-line ``Path(tmp_path).unlink(missing_ok=True)`` shape placed the unlink
    AFTER the subprocess call — a TimeoutExpired raised by subprocess skipped the
    cleanup line and leaked the tempfile. The ``TemporaryDirectory`` migration
    makes ``__exit__`` handle cleanup regardless of how the body exits.

    TimeoutExpired is a subclass of subprocess.SubprocessError (NOT of
    FileNotFoundError) — the broad ``except Exception`` clause catches it and
    routes through ``named_swallow`` (the swallow-for-anything-other-than-
    FileNotFoundError path). The witness is the same Finding as the unexpected-
    ValueError path below (asserted in the next test); here we assert the
    TemporaryDirectory cleanup invariant.
    """
    scratch_root = tmp_path / "tempdir-root"
    scratch_root.mkdir()
    _TrackingTempDir._seen = []
    monkeypatch.setattr(
        dpzc.tempfile,
        "TemporaryDirectory",
        _tracking_tempdir_confined_to(scratch_root),
    )

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=30)

    monkeypatch.setattr(dpzc.subprocess, "run", fake_run)

    # Silence the named_swallow ``log_emitter`` WARNING (the witness fires for
    # TimeoutExpired too — asserted explicitly in the next test; here the
    # focus is the tempdir cleanup invariant, not the log emission).
    with caplog.at_level(logging.WARNING, logger="lawvm.core.named_swallow"):
        result = dpzc._pdf_bytes_to_text(b"\x25\x50\x44\x46fakepdf")

    # Recovery preserved — None returned on subprocess failure.
    assert result is None
    # TemporaryDirectory was used and cleaned up.
    assert _TrackingTempDir._seen, "TemporaryDirectory was never used"
    for tmp in _TrackingTempDir._seen:
        assert Path(tmp).parent == scratch_root, (
            f"TemporaryDirectory created outside the owned root: {tmp}"
        )
        assert not Path(tmp).exists(), f"TemporaryDirectory leaked: {tmp}"
    _assert_no_orphaned_diff_pdf_tempdirs(scratch_root)
    # The named_swallow Finding fires for TimeoutExpired too (the broad-except
    # path catches it; FileNotFoundError is the only narrow-silent branch).
    assert any(
        "diff_pdf_xml_corrigenda_pdf_bytes_to_text_subprocess" in record.getMessage()
        and "TimeoutExpired" in record.getMessage()
        for record in caplog.records
    )


# ---------------------------------------------------------------------------
# Test 2: unexpected-subprocess swallow routes through named_swallow (§1.10)
# ---------------------------------------------------------------------------

def test_pdf_bytes_to_text_witnesses_unexpected_subprocess_error_via_named_swallow(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    """D8/C4 guard-liveness: the unexpected-subprocess ``except Exception``
    swallow MUST route through ``named_swallow`` so a typed Finding surfaces
    via ``log_emitter`` (the prior shape silently returned None).

    Drives a synthesized known-violating input (``subprocess.run`` raising
    ValueError — a non-FileNotFoundError, non-TimeoutExpired-on-SubprocessError
    branch) through the production path and asserts the typed Finding fires
    with ``rule_id="diff_pdf_xml_corrigenda_pdf_bytes_to_text_subprocess"``.
    """
    scratch_root = tmp_path / "tempdir-root"
    scratch_root.mkdir()
    _TrackingTempDir._seen = []
    monkeypatch.setattr(
        dpzc.tempfile,
        "TemporaryDirectory",
        _tracking_tempdir_confined_to(scratch_root),
    )

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise ValueError("simulated unexpected subprocess.run error")

    monkeypatch.setattr(dpzc.subprocess, "run", fake_run)

    # ``named_swallow`` writes via ``logging.getLogger("lawvm.core.named_swallow")``
    # — capture WARNING level to witness the typed Finding's render line.
    with caplog.at_level(logging.WARNING, logger="lawvm.core.named_swallow"):
        result = dpzc._pdf_bytes_to_text(b"\x25\x50\x44\x46fakepdf")

    # Recovery preserved — None returned on unexpected subprocess error.
    assert result is None
    # TemporaryDirectory was used and cleaned up (no leak regression).
    assert _TrackingTempDir._seen, "TemporaryDirectory was never used"
    for tmp in _TrackingTempDir._seen:
        assert Path(tmp).parent == scratch_root, (
            f"TemporaryDirectory created outside the owned root: {tmp}"
        )
        assert not Path(tmp).exists(), f"TemporaryDirectory leaked: {tmp}"
    _assert_no_orphaned_diff_pdf_tempdirs(scratch_root)
    # The typed named_swallow Finding was logged via log_emitter — stderr
    # WARNING visibility per §1.10 (never silent).
    assert any(
        "diff_pdf_xml_corrigenda_pdf_bytes_to_text_subprocess" in record.getMessage()
        and "ValueError" in record.getMessage()
        for record in caplog.records
    ), (
        "Expected named_swallow Finding with "
        "rule_id=diff_pdf_xml_corrigenda_pdf_bytes_to_text_subprocess and "
        "exception_type=ValueError in the log; got: "
        + "; ".join(r.getMessage() for r in caplog.records)
    )


# ---------------------------------------------------------------------------
# Test 3: happy-path return shape preserved (negative test, §2.9)
# ---------------------------------------------------------------------------

def test_pdf_bytes_to_text_happy_path_returns_decoded_stdout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sanity guard (§2.9): the TemporaryDirectory migration preserves the
    happy-path return shape (decoded stdout on pdftotext success).
    """
    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout=b"PDF text content", stderr=b""
        )

    monkeypatch.setattr(dpzc.subprocess, "run", fake_run)

    result = dpzc._pdf_bytes_to_text(b"\x25\x50\x44\x46fakepdf")
    assert result == "PDF text content"


# ---------------------------------------------------------------------------
# Test 4: FileNotFoundError stays silent (pdftotext binary missing — matched
# the prior swallow's intent; unchanged by the migration).
# ---------------------------------------------------------------------------

def test_pdf_bytes_to_text_file_not_found_error_stays_silent(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Negative test (§2.9): FileNotFoundError (pdftotext not installed) is
    silent — the narrow-narrowed branch returns None without firing the
    ``named_swallow`` witness. Matches the prior swallow's intent (a missing
    poppler-utils install is not a swallowed FAILURE — it's an environmental
    invariant surfaced elsewhere).
    """
    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise FileNotFoundError(2, "No such file or directory", "pdftotext")

    monkeypatch.setattr(dpzc.subprocess, "run", fake_run)

    with caplog.at_level(logging.WARNING, logger="lawvm.core.named_swallow"):
        result = dpzc._pdf_bytes_to_text(b"\x25\x50\x44\x46fakepdf")

    assert result is None
    # No named_swallow Finding — FileNotFoundError is the narrow silent branch.
    assert not any(
        "diff_pdf_xml_corrigenda_pdf_bytes_to_text_subprocess" in record.getMessage()
        for record in caplog.records
    )


# ---------------------------------------------------------------------------
# Control: the leak scan reports an owned leak, ignores foreign artifacts
# ---------------------------------------------------------------------------


def test_tempdir_leak_scan_reads_only_the_owned_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both directions of the owned-root scan, through the same assertion.

    The scan reads the directory this test owns. The parent implementation read
    ``Path(tempfile.gettempdir()).glob("diff_pdf_xml_corrigenda_*")`` instead:
    whatever any process left in the system temp root. This control reproduces
    that read without writing into the real shared root. It gives the default
    temp lookup a simulated shared root under ``tmp_path`` and seeds a matching
    sibling directory there, so the parent population is non-empty while the
    owned-root scan stays green. The producer of that sibling is this control;
    the Stage 2 capture that motivated the fix could not name the producer of
    the artifact it saw.

    A matching directory the invocation left behind in its own root is a leak
    and must fail naming that path.
    """
    simulated_shared_root = tmp_path / "simulated-shared-temp-root"
    simulated_shared_root.mkdir()
    scratch_root = tmp_path / "tempdir-root"
    scratch_root.mkdir()
    real_shared_root = Path(tempfile.gettempdir())
    assert simulated_shared_root.is_relative_to(tmp_path)
    assert real_shared_root != simulated_shared_root

    sibling = simulated_shared_root / "diff_pdf_xml_corrigenda_sibling_other_worker"
    sibling.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(simulated_shared_root))

    # The parent's read, at the scoped default root, sees the sibling and fails
    # on it. Nothing this control created reaches the same read of the real
    # shared root.
    with pytest.raises(AssertionError) as parent_failure:
        parent_population = sorted(Path(tempfile.gettempdir()).glob("diff_pdf_xml_corrigenda_*"))
        assert not parent_population, (
            "orphaned diff_pdf_xml_corrigenda_* tempdirs (TemporaryDirectory leak): "
            f"{parent_population}"
        )
    assert str(sibling) in str(parent_failure.value)
    assert sibling not in set(real_shared_root.glob("diff_pdf_xml_corrigenda_*"))

    _assert_no_orphaned_diff_pdf_tempdirs(scratch_root)

    leaked = scratch_root / "diff_pdf_xml_corrigenda_leaked"
    leaked.mkdir()
    with pytest.raises(AssertionError) as raised:
        _assert_no_orphaned_diff_pdf_tempdirs(scratch_root)
    assert str(leaked) in str(raised.value)
