#!/usr/bin/env python3
"""Check that the critical-path frontier snapshot is committed and intact.

The snapshot stays valid when later commits do not edit it. A missing file,
a dirty copy, or a missing required section fails. This does not decide
whether a legal construction is complete, and it does not require a frontier
edit in every commit.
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
    """A committed frontier snapshot holds until the file is missing or dirty.

    ``head`` may be newer than ``frontier_commit``. That distance is a
    freshness fact for the caller, not a failure of the snapshot.
    """
    return bool(head) and not dirty and frontier_commit is not None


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
    if dirty:
        lines.append("frontier stale: worktree differs from HEAD")
        code = 2
    elif frontier_commit is None:
        lines.append("frontier stale: file is not in HEAD")
        code = 2
    elif not frontier_is_current(head=head, frontier_commit=frontier_commit, dirty=dirty):
        lines.append("frontier stale: snapshot is not committed")
        code = 2
    else:
        behind = _commits_after(repo, frontier_commit, head)
        if behind == 0:
            lines.append("frontier current")
        else:
            lines.append(
                f"frontier snapshot: {frontier_commit} is {behind} commits behind {head}"
            )
        code = 0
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
        "A later commit does not by itself require a frontier edit."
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
