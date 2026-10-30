#!/usr/bin/env python3
"""Fail when the critical-path frontier is not the latest master commit.

This checks process state only: the frontier file is in HEAD, matches that
commit, and still contains its required sections. It does not decide whether
a legal construction is complete.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

FRONTIER_RELATIVE = "notes/frontier.md"
REQUIRED_HEADINGS = ("OBJECTIVE", "J5", "W2D", "NEXT", "RESERVED", "DONE WHEN")


def missing_headings(text: str) -> tuple[str, ...]:
    """Return required section names that are not markdown headings."""
    present = {line[3:].strip() for line in text.splitlines() if line.startswith("## ")}
    return tuple(name for name in REQUIRED_HEADINGS if name not in present)


def frontier_is_current(
    *,
    head: str,
    frontier_commit: str | None,
    dirty: bool,
) -> bool:
    """The frontier is current only when HEAD itself last changed it."""
    return not dirty and frontier_commit is not None and frontier_commit == head


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=False,
        capture_output=True,
        text=True,
    )


def _git_ok(repo: Path, *args: str) -> str:
    result = _git(repo, *args)
    if result.returncode != 0:
        message = result.stderr.strip() or f"git {' '.join(args)} failed"
        raise SystemExit(message)
    return result.stdout.strip()


def _commits_after(repo: Path, older: str, head: str) -> int:
    if older == head:
        return 0
    raw = _git_ok(repo, "rev-list", "--count", f"{older}..{head}")
    return int(raw)


def evaluate(repo: Path, frontier_relative: str = FRONTIER_RELATIVE) -> tuple[int, str]:
    """Return a process exit code and a status report."""
    head = _git_ok(repo, "rev-parse", "HEAD")
    frontier_commit = _git_ok(repo, "log", "-1", "--format=%H", "--", frontier_relative) or None
    dirty = bool(_git_ok(repo, "status", "--porcelain", "--", frontier_relative))
    lines = [
        f"HEAD {head}",
        f"frontier_commit {frontier_commit or 'absent'}",
    ]
    if dirty:
        lines.append(f"dirty {frontier_relative}")
    if frontier_is_current(head=head, frontier_commit=frontier_commit, dirty=dirty):
        lines.append("frontier current")
        code = 0
    else:
        if frontier_commit is None:
            lines.append("frontier stale: file is not in HEAD")
        elif dirty:
            lines.append("frontier stale: worktree differs from HEAD")
        else:
            behind = _commits_after(repo, frontier_commit, head)
            lines.append(f"frontier stale: {frontier_commit} is {behind} commits behind {head}")
        code = 2
    path = repo / frontier_relative
    if not path.is_file():
        lines.append(f"missing file {frontier_relative}")
        code = 2
    else:
        absent = missing_headings(path.read_text(encoding="utf-8"))
        if absent:
            lines.append("missing headings: " + ", ".join(absent))
            code = 2
    lines.append(
        "Refresh the frontier in the same commit that advances master."
    )
    return code, "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root. Default: parent of this script.",
    )
    args = parser.parse_args(argv)
    code, report = evaluate(args.repo)
    sys.stdout.write(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
