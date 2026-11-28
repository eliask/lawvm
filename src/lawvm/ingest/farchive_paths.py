"""Engine-free farchive path resolution shared by the reading substrate.

This leaf owns the single data-root precedence used by both the ingestion
substrate and the engine-side corpus store. It has no amendment/PIT/dimension
dependency, so a substrate module may import it without carrying the engine.
"""

import os
from pathlib import Path

__all__ = ["repo_root", "resolve_farchive_path"]


def repo_root() -> Path:
    """Repo root derived from this module's location (src/lawvm/ingest/...)."""

    return Path(__file__).resolve().parents[3]


def resolve_farchive_path(
    name: str,
    *,
    explicit_env: str = "LAWVM_FARCHIVE_DB",
) -> tuple[Path, str]:
    """Resolve a corpus-archive path through a single precedence chokepoint.

    Precedence (highest first):
        1. ``$<explicit_env>`` — explicit file path override (used as-is).
           Defaults to ``LAWVM_FARCHIVE_DB`` (the finlex corpus); callers for
           other corpora pass their own var (e.g. ``LAWVM_HE_FARCHIVE_DB``).
        2. ``$LAWVM_CANONICAL_DATA_ROOT/data/<name>`` — canonical data checkout,
           set by scripts/setup_worktree_links.sh in git worktrees.
        3. ``<repo_root>/data/<name>`` — module-relative repo-root default
           (replaces the historical cwd-relative ``data/<name>``).

    Returns ``(resolved_path, precedence_rule)`` where ``precedence_rule`` is a
    short human-readable label naming which rule produced the path (used in the
    fail-loud diagnostic).
    """

    explicit = os.environ.get(explicit_env)
    if explicit:
        return Path(explicit), f"{explicit_env} (explicit file override)"

    canonical_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if canonical_root:
        return (
            Path(canonical_root) / "data" / name,
            "LAWVM_CANONICAL_DATA_ROOT/data/" + name,
        )

    return repo_root() / "data" / name, "repo-root data/" + name
