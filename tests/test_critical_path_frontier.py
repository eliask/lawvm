"""The critical-path frontier check keeps a committed snapshot after later commits."""

import importlib.util
import subprocess
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = _ROOT / "scripts" / "critical_path_frontier.py"
_SPEC = importlib.util.spec_from_file_location("critical_path_frontier", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_CLI = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_CLI)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "frontier@example.com")
    _git(repo, "config", "user.name", "frontier")
    note = repo / "notes"
    note.mkdir()
    frontier = note / "frontier.md"
    frontier.write_text(
        "\n".join(f"## {name}" for name in _CLI.REQUIRED_HEADINGS) + "\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "frontier")
    return repo


def test_matching_head_is_current() -> None:
    assert _CLI.frontier_is_current(head="abc", frontier_commit="abc", dirty=False)
    assert _CLI.frontier_is_current(head="abc", frontier_commit="def", dirty=False)
    assert not _CLI.frontier_is_current(head="abc", frontier_commit="abc", dirty=True)
    assert not _CLI.frontier_is_current(head="abc", frontier_commit=None, dirty=False)
    assert not _CLI.frontier_is_current(head="", frontier_commit="def", dirty=False)


def test_missing_heading_is_named() -> None:
    assert _CLI.missing_headings("## OBJECTIVE\n") == (
        "J5",
        "W2D",
        "NEXT",
        "RESERVED",
        "DONE WHEN",
    )


def test_repo_snapshot_survives_a_later_commit(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    code, report = _CLI.evaluate(repo)
    assert code == 0
    assert "frontier current" in report

    (repo / "other.txt").write_text("later\n", encoding="utf-8")
    _git(repo, "add", "other.txt")
    _git(repo, "commit", "-m", "later")
    code, report = _CLI.evaluate(repo)
    assert code == 0
    assert "frontier snapshot:" in report
    assert "1 commits behind" in report
    assert "frontier stale" not in report


def test_dirty_frontier_is_stale(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    frontier = repo / "notes" / "frontier.md"
    frontier.write_text(frontier.read_text(encoding="utf-8") + "edit\n", encoding="utf-8")
    code, report = _CLI.evaluate(repo)
    assert code == 2
    assert "worktree differs from HEAD" in report
