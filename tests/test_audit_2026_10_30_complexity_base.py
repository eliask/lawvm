"""Review base is printed, and a missing base is not a zero-signal report."""

import subprocess
from pathlib import Path

from scripts.complexity_diff_report import main


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _commit(repo: Path, message: str, *args: str) -> None:
    _git(
        repo,
        "-c",
        "user.email=complexity@example.com",
        "-c",
        "user.name=complexity",
        "commit",
        "-m",
        message,
        *args,
    )


def _assert_unavailable(text: str) -> None:
    assert "unavailable" in text
    assert "clean" not in text.lower()
    assert "\n  none\n" not in text
    assert "Signals:" not in text


def test_review_base_spans_code_commit_and_default_head_parent_does_not(tmp_path, monkeypatch, capsys) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _commit(repo, "parent", "--allow-empty")
    parent = _git(repo, "rev-parse", "HEAD")
    code_path = repo / "code_commit.py"
    code_path.write_text(
        "def added(row: tuple[str, str, str, str]) -> None:\n    return None\n",
        encoding="utf-8",
    )
    _git(repo, "add", "--", "code_commit.py")
    _commit(repo, "code")
    (repo / "README.md").write_text("docs only\n", encoding="utf-8")
    _git(repo, "add", "--", "README.md")
    _commit(repo, "docs")

    monkeypatch.chdir(repo)
    assert main([]) == 0
    default = capsys.readouterr().out
    assert "Compared base HEAD^ head HEAD." in default
    assert "code_commit.py" not in default
    assert "Signals: 0" in default
    assert "\n  none\n" in default

    assert main(["--base", parent]) == 0
    reviewed = capsys.readouterr().out
    assert f"Compared base {parent} head HEAD." in reviewed
    assert "wide_positional_tuple" in reviewed
    assert "code_commit.py" in reviewed
    assert "unavailable" not in reviewed


def test_unavailable_base_or_git_failure_is_not_a_zero_signal_report(tmp_path, monkeypatch, capsys) -> None:
    empty = tmp_path / "not-a-repo"
    empty.mkdir()
    monkeypatch.chdir(empty)
    assert main([]) == 0
    default = capsys.readouterr().out
    _assert_unavailable(default)
    assert "Compared base HEAD^ head HEAD." in default
    assert main(["--working-tree"]) == 0
    working = capsys.readouterr().out
    _assert_unavailable(working)
    assert "Compared base HEAD head working-tree." in working

    assert main(["--base"]) == 0
    missing = capsys.readouterr().out
    _assert_unavailable(missing)
    assert "Compared base (not provided) head HEAD." in missing

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _commit(repo, "only", "--allow-empty")
    monkeypatch.chdir(repo)
    assert main(["--base", "does-not-exist"]) == 0
    bad = capsys.readouterr().out
    _assert_unavailable(bad)
    assert "Compared base does-not-exist head HEAD." in bad
